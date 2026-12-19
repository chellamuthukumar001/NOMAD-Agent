"""FastAPI application exposing NOMAD control-plane REST and WebSocket endpoints."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from nomad.core.config import Settings
from nomad.core.errors import ConfigError
from nomad.core.ids import utc_now
from nomad.core.models import ApprovalRequest, SkillStatus, Task, TaskBudget
from nomad.memory.retrieval import MemoryRetriever
from nomad.memory.seed import seed_starter_memories
from nomad.memory.semantic import SemanticStore
from nomad.models.factory import build_provider
from nomad.models.protocol import ModelProvider
from nomad.observability.replay import ReplayEngine
from nomad.observability.tracing import TaskTracer
from nomad.orchestrator.loop import AgentOrchestrator
from nomad.policy.approvals import ApprovalDecisionKind, ApprovalService
from nomad.policy.audit import AuditLogger
from nomad.policy.engine import PolicyEngine
from nomad.policy.loader import PolicyConfig, load_policy
from nomad.policy.snapshots import SnapshotManager
from nomad.scheduler.protocol import ScheduleJob
from nomad.scheduler.service import SchedulerManager
from nomad.scheduler.webhooks import build_webhook_event, verify_webhook_signature
from nomad.skills.registry import SkillRegistry
from nomad.storage.sqlite import SQLiteStorage
from nomad.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from nomad.tools.http import HttpFetchTool
from nomad.tools.registry import ToolRegistry
from nomad.tools.shell import RunCommandTool, build_sandbox_runner


class CreateTaskBody(BaseModel):
    goal: str = Field(min_length=1)
    user_id: str | None = None
    dry_run: bool = False
    execute: bool = False
    max_steps: int | None = None
    max_cost_usd: float | None = None


class DecideApprovalBody(BaseModel):
    decision: Literal["approve_once", "approve_session", "deny"]
    decided_by: str | None = None


class CreateMemoryBody(BaseModel):
    user_id: str | None = None
    subject: str
    predicate: str
    object_value: str
    provenance_excerpt: str = ""


class UpdatePolicyBody(BaseModel):
    yaml_content: str


class CreateScheduleBody(BaseModel):
    name: str
    kind: str = "cron"
    spec: dict[str, Any] = Field(default_factory=dict)
    task_template: str
    mode: str = "suggest_only"
    user_id: str | None = None


def _build_default_tools(settings: Settings) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(ReadFileTool())
    reg.register(WriteFileTool())
    reg.register(ListFilesTool())
    reg.register(DeleteFileTool())
    reg.register(HttpFetchTool())
    runner = build_sandbox_runner(settings)
    reg.register(RunCommandTool(runner, timeout_s=settings.sandbox_timeout_s))
    return reg


def create_app(
    settings: Settings | None = None,
    *,
    provider: ModelProvider | None = None,
) -> FastAPI:
    """App factory used by uvicorn and FastAPI TestClient."""
    cfg = settings or Settings()
    cfg.ensure_dirs()
    storage = SQLiteStorage(cfg.db_path)
    scheduler = SchedulerManager()
    ws_clients: set[WebSocket] = set()
    pending_approvals: dict[UUID, asyncio.Future[ApprovalDecisionKind]] = {}
    running_tasks: dict[UUID, asyncio.Task[None]] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await storage.init()
        await SkillRegistry(storage, cfg.skills_dir).sync_from_disk(activate_bundled=True)
        await seed_starter_memories(storage, cfg.default_user_id)
        try:
            yield
        finally:
            for bg in list(running_tasks.values()):
                bg.cancel()
            await storage.close()

    app = FastAPI(title="NOMAD API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = cfg
    app.state.storage = storage
    app.state.scheduler = scheduler
    app.state.pending_approvals = pending_approvals

    async def broadcast(event: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(ws_clients):
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            ws_clients.discard(ws)

    async def web_approval_handler(req: ApprovalRequest) -> ApprovalDecisionKind:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[ApprovalDecisionKind] = loop.create_future()
        pending_approvals[req.id] = fut
        await broadcast(
            {
                "type": "approval.requested",
                "approval": req.model_dump(mode="json"),
            }
        )
        try:
            return await asyncio.wait_for(fut, timeout=cfg.approval_timeout_s)
        except TimeoutError:
            return "expired"
        finally:
            pending_approvals.pop(req.id, None)

    def _build_orchestrator() -> AgentOrchestrator:
        resolved_provider = provider if provider is not None else build_provider(cfg)
        policy = PolicyEngine(load_policy(cfg.policy_path))
        audit = AuditLogger(storage)
        approvals = ApprovalService(storage, audit, timeout_s=cfg.approval_timeout_s)
        snapshots = SnapshotManager(storage, cfg.snapshot_dir)
        return AgentOrchestrator(
            storage=storage,
            provider=resolved_provider,
            tools=_build_default_tools(cfg),
            tracer=TaskTracer(storage, otel_enabled=cfg.otel_enabled),
            workspace_dir=cfg.workspace_dir,
            policy=policy,
            audit=audit,
            approvals=approvals,
            snapshots=snapshots,
            approval_handler=web_approval_handler,
            memory_retriever=MemoryRetriever(storage),
            skill_registry=SkillRegistry(storage, cfg.skills_dir, audit=audit),
        )

    async def _run_in_background(task: Task, *, resume: bool) -> None:
        async def on_event(ev: str, payload: dict[str, Any]) -> None:
            await broadcast(
                {"type": f"task.{ev}", "task_id": str(task.id), "payload": payload}
            )

        try:
            orch = _build_orchestrator()
            if resume:
                await orch.resume_task(task.id, on_event=on_event)
            else:
                await orch.run_task(task, on_event=on_event)
        except Exception as exc:
            await broadcast(
                {
                    "type": "task.error",
                    "task_id": str(task.id),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
        finally:
            running_tasks.pop(task.id, None)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    @app.get("/api/meta")
    async def meta() -> dict[str, Any]:
        policy_version = "1.0"
        p = Path(cfg.policy_path)
        if p.exists():
            try:
                policy_version = load_policy(p).version
            except Exception:
                policy_version = "unknown"
        return {
            "name": "NOMAD",
            "version": "0.1.0",
            "provider": cfg.provider,
            "model": cfg.openrouter_model if cfg.provider == "openrouter" else cfg.provider,
            "sandbox_backend": cfg.sandbox_backend,
            "policy_version": policy_version,
        }

    # --- Tasks & Replay ---
    @app.get("/api/tasks")
    async def list_tasks(limit: int = 50) -> list[dict[str, Any]]:
        tasks = await storage.list_tasks(limit=limit)
        return [t.model_dump(mode="json") for t in tasks]

    @app.post("/api/tasks", status_code=201)
    async def create_task(body: CreateTaskBody) -> dict[str, Any]:
        task = Task(
            user_id=body.user_id or cfg.default_user_id,
            channel_id="api",
            goal=body.goal,
            dry_run=body.dry_run,
            budget=TaskBudget(
                max_steps=body.max_steps or cfg.default_max_steps,
                max_tokens=cfg.default_max_tokens,
                max_wall_clock_s=cfg.default_max_wall_clock_s,
                max_cost_usd=(
                    body.max_cost_usd
                    if body.max_cost_usd is not None
                    else cfg.default_max_cost_usd
                ),
            ),
        )
        await storage.create_task(task)
        payload = task.model_dump(mode="json")

        if body.execute:
            try:
                _build_orchestrator()
            except ConfigError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            running_tasks[task.id] = asyncio.create_task(
                _run_in_background(task, resume=True)
            )

        await broadcast({"type": "task.created", "task": payload})
        return payload

    @app.post("/api/tasks/{task_id}/run")
    async def run_existing_task(task_id: UUID) -> dict[str, Any]:
        task = await storage.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        if task_id in running_tasks:
            raise HTTPException(status_code=409, detail="Task is already running")
        try:
            _build_orchestrator()
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        running_tasks[task.id] = asyncio.create_task(_run_in_background(task, resume=True))
        return {"started": True, "task_id": str(task.id)}

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: UUID) -> dict[str, Any]:
        task = await storage.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return task.model_dump(mode="json")

    @app.delete("/api/tasks/{task_id}")
    async def delete_task(task_id: UUID) -> dict[str, bool]:
        bg = running_tasks.pop(task_id, None)
        if bg is not None:
            bg.cancel()
        deleted = await storage.delete_task(task_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Task not found")
        await broadcast({"type": "task.deleted", "task_id": str(task_id)})
        return {"deleted": True}

    @app.get("/api/tasks/{task_id}/replay")
    async def replay_task(task_id: UUID) -> dict[str, Any]:
        try:
            report = await ReplayEngine(storage).replay(task_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "task_id": str(report.task_id),
            "goal": report.goal,
            "final_status": report.final_status,
            "model_calls": report.model_calls,
            "tool_calls": report.tool_calls,
            "sandbox_execs": report.sandbox_execs,
            "errors": report.errors,
            "total_input_tokens": report.total_input_tokens,
            "total_output_tokens": report.total_output_tokens,
            "total_cost_usd": report.total_cost_usd,
            "total_latency_ms": report.total_latency_ms,
            "steps": [
                {
                    "seq": s.seq,
                    "kind": s.kind.value,
                    "summary": s.summary,
                    "tokens": s.input_tokens + s.output_tokens,
                    "cost_usd": s.cost_usd,
                    "latency_ms": s.latency_ms,
                    "detail": s.raw,
                }
                for s in report.steps
            ],
        }

    # --- Interactive Approvals ---
    @app.get("/api/approvals")
    async def list_approvals(status: str | None = None) -> list[dict[str, Any]]:
        reqs = await storage.list_approvals(status=status)
        return [r.model_dump(mode="json") for r in reqs]

    @app.post("/api/approvals/{approval_id}/decide")
    async def decide_approval(approval_id: UUID, body: DecideApprovalBody) -> dict[str, Any]:
        fut = pending_approvals.get(approval_id)
        if fut is not None and not fut.done():
            fut.set_result(body.decision)
            await broadcast(
                {
                    "type": "approval.decided",
                    "approval_id": str(approval_id),
                    "decision": body.decision,
                }
            )
            return {"resolved": True, "live": True, "decision": body.decision}

        # Fallback: update persisted pending record if no live waiter is attached.
        existing = [r for r in await storage.list_approvals() if r.id == approval_id]
        if not existing:
            raise HTTPException(status_code=404, detail="Approval request not found")
        req = existing[0]
        if req.status != "pending":
            raise HTTPException(status_code=409, detail=f"Approval already {req.status}")
        req.status = "denied" if body.decision == "deny" else "approved"
        req.scope = "session" if body.decision == "approve_session" else "once"
        req.decided_by = body.decided_by or cfg.default_user_id
        req.decided_at = utc_now()
        await storage.update_approval(req)
        await AuditLogger(storage).append(
            event_type="approval.decided",
            user_id=req.decided_by,
            task_id=req.task_id,
            payload={
                "approval_id": str(req.id),
                "tool_name": req.tool_name,
                "status": req.status,
                "scope": req.scope,
            },
        )
        return {"resolved": True, "live": False, "decision": body.decision}

    # --- Skills ---
    @app.get("/api/skills")
    async def list_skills() -> list[dict[str, Any]]:
        reg = SkillRegistry(storage, cfg.skills_dir)
        skills = await reg.list_all()
        return [s.model_dump(mode="json") for s in skills]

    @app.post("/api/skills/{slug}/{version}/demote")
    async def demote_skill(slug: str, version: str) -> dict[str, Any]:
        rec = await storage.get_skill(slug, version)
        if rec is None:
            raise HTTPException(status_code=404, detail="Skill not found")
        rec.status = SkillStatus.DEMOTED
        rec.updated_at = utc_now()
        await storage.upsert_skill(rec)
        await AuditLogger(storage).append(
            event_type="skill.manual_demote",
            user_id=cfg.default_user_id,
            payload={"slug": slug, "version": version},
        )
        return rec.model_dump(mode="json")

    # --- Memory ---
    @app.get("/api/memory")
    async def list_memory(
        user_id: str | None = None, status: str | None = "active"
    ) -> list[dict[str, Any]]:
        uid = user_id or cfg.default_user_id
        facts = await SemanticStore(storage).list(user_id=uid, status=status)
        return [f.model_dump(mode="json") for f in facts]

    @app.post("/api/memory", status_code=201)
    async def create_memory(body: CreateMemoryBody) -> dict[str, Any]:
        uid = body.user_id or cfg.default_user_id
        mem, superseded = await SemanticStore(storage).remember(
            user_id=uid,
            subject=body.subject,
            predicate=body.predicate,
            object_value=body.object_value,
            provenance_excerpt=body.provenance_excerpt,
        )
        return {
            "memory": mem.model_dump(mode="json"),
            "superseded_ids": [str(s.id) for s in superseded],
        }

    @app.delete("/api/memory/{mem_id}")
    async def delete_memory(mem_id: UUID, user_id: str | None = None) -> dict[str, bool]:
        uid = user_id or cfg.default_user_id
        deleted = await SemanticStore(storage).delete(uid, mem_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Memory not found")
        return {"deleted": True}

    # --- Cost Metrics ---
    @app.get("/api/metrics/cost")
    async def cost_metrics() -> dict[str, Any]:
        tasks = await storage.list_tasks(limit=200)
        series = [
            {
                "task_id": str(t.id)[:8],
                "created_at": t.created_at.isoformat(),
                "status": t.status.value,
                "cost_usd": t.usage.cost_usd,
                "tokens": t.usage.total_tokens,
                "steps": t.usage.steps,
            }
            for t in reversed(tasks)
        ]
        return {
            "total_tasks": len(tasks),
            "total_cost_usd": round(sum(t.usage.cost_usd for t in tasks), 6),
            "total_tokens": sum(t.usage.total_tokens for t in tasks),
            "series": series,
        }

    # --- Audit ---
    @app.get("/api/audit")
    async def list_audit(limit: int = 100) -> list[dict[str, Any]]:
        entries = await storage.list_audit(limit=limit)
        return [e.model_dump(mode="json") for e in entries]

    @app.get("/api/audit/verify")
    async def verify_audit() -> dict[str, Any]:
        report = await AuditLogger(storage).verify_integrity()
        return {
            "ok": report.ok,
            "entries_checked": report.entries_checked,
            "broken_at_seq": report.broken_at_seq,
            "reason": report.reason,
        }

    # --- Policy editor ---
    @app.get("/api/policy")
    async def get_policy() -> dict[str, Any]:
        p = Path(cfg.policy_path)
        raw_yaml = p.read_text(encoding="utf-8") if p.exists() else ""
        parsed = load_policy(p).model_dump(mode="json") if p.exists() else {}
        return {"path": str(p), "yaml_content": raw_yaml, "parsed": parsed}

    @app.put("/api/policy")
    async def update_policy(body: UpdatePolicyBody) -> dict[str, Any]:
        try:
            raw = yaml.safe_load(body.yaml_content)
            if not isinstance(raw, dict):
                raise ValueError("Policy YAML must be a mapping at root.")
            validated = PolicyConfig.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid policy YAML: {exc}") from exc

        p = Path(cfg.policy_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body.yaml_content, encoding="utf-8")
        await AuditLogger(storage).append(
            event_type="policy.updated",
            user_id=cfg.default_user_id,
            payload={"path": str(p), "version": validated.version},
        )
        return {"ok": True, "version": validated.version}

    # --- Scheduler & Webhooks ---
    @app.get("/api/scheduler")
    async def list_schedules() -> dict[str, Any]:
        return {
            "jobs": [j.model_dump(mode="json") for j in scheduler.list_jobs()],
            "events": [e.model_dump(mode="json") for e in scheduler.list_events()],
        }

    @app.post("/api/scheduler", status_code=201)
    async def create_schedule(body: CreateScheduleBody) -> dict[str, Any]:
        job = ScheduleJob(
            user_id=body.user_id or cfg.default_user_id,
            name=body.name,
            kind=body.kind,  # type: ignore[arg-type]
            spec=body.spec,
            task_template=body.task_template,
            mode=body.mode,  # type: ignore[arg-type]
        )
        scheduler.add_job(job)
        return job.model_dump(mode="json")

    @app.delete("/api/scheduler/{job_id}")
    async def delete_schedule(job_id: UUID) -> dict[str, bool]:
        if not scheduler.remove_job(job_id):
            raise HTTPException(status_code=404, detail="Schedule job not found")
        return {"deleted": True}

    @app.post("/api/webhooks/{job_id}")
    async def ingest_webhook(job_id: UUID, request: Request) -> dict[str, Any]:
        job = scheduler.get_job(job_id)
        if job is None or job.kind != "webhook":
            raise HTTPException(status_code=404, detail="Webhook job not found")
        raw_body = await request.body()
        secret = str(job.spec.get("secret", ""))
        sig = request.headers.get("X-NOMAD-Signature", "")
        if secret and not verify_webhook_signature(secret, raw_body, sig):
            raise HTTPException(status_code=401, detail="Invalid webhook HMAC signature")
        payload = await request.json()
        ev = build_webhook_event(job, payload if isinstance(payload, dict) else {"data": payload})
        scheduler.record_event(ev)
        await broadcast({"type": "webhook.event", "event": ev.model_dump(mode="json")})
        return {"accepted": True, "mode": job.mode}

    # --- WebSocket live updates ---
    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await websocket.accept()
        ws_clients.add(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_clients.discard(websocket)

    # --- Optional bundled React SPA (Hugging Face Spaces / single-container deploys) ---
    dist_dir = Path("web/dist")
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        async def spa_index() -> FileResponse:
            return FileResponse(dist_dir / "index.html")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith(("api/", "ws/")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            try:
                candidate.relative_to(dist_dir.resolve())
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="Not found") from exc
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app
