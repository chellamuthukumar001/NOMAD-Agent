"""FastAPI application exposing AEGIS control-plane REST and WebSocket endpoints."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from aegis.core.config import Settings
from aegis.core.models import Task, TaskBudget
from aegis.memory.semantic import SemanticStore
from aegis.observability.replay import ReplayEngine
from aegis.policy.audit import AuditLogger
from aegis.policy.loader import PolicyConfig, load_policy
from aegis.scheduler.protocol import ScheduleJob
from aegis.scheduler.service import SchedulerManager
from aegis.scheduler.webhooks import build_webhook_event, verify_webhook_signature
from aegis.skills.registry import SkillRegistry
from aegis.storage.sqlite import SQLiteStorage


class CreateTaskBody(BaseModel):
    goal: str = Field(min_length=1)
    user_id: str | None = None
    dry_run: bool = False
    max_steps: int | None = None
    max_cost_usd: float | None = None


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


def create_app(settings: Settings | None = None) -> FastAPI:
    """App factory used by uvicorn and FastAPI TestClient."""
    cfg = settings or Settings()
    cfg.ensure_dirs()
    storage = SQLiteStorage(cfg.db_path)
    scheduler = SchedulerManager()
    ws_clients: set[WebSocket] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await storage.init()
        try:
            yield
        finally:
            await storage.close()

    app = FastAPI(title="AEGIS API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = cfg
    app.state.storage = storage
    app.state.scheduler = scheduler

    async def broadcast(event: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(ws_clients):
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            ws_clients.discard(ws)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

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
        await broadcast({"type": "task.created", "task": payload})
        return payload

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: UUID) -> dict[str, Any]:
        task = await storage.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return task.model_dump(mode="json")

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
                }
                for s in report.steps
            ],
        }

    # --- Approvals ---
    @app.get("/api/approvals")
    async def list_approvals(status: str | None = None) -> list[dict[str, Any]]:
        reqs = await storage.list_approvals(status=status)
        return [r.model_dump(mode="json") for r in reqs]

    # --- Skills ---
    @app.get("/api/skills")
    async def list_skills() -> list[dict[str, Any]]:
        reg = SkillRegistry(storage, cfg.skills_dir)
        skills = await reg.list_all()
        return [s.model_dump(mode="json") for s in skills]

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
        sig = request.headers.get("X-AEGIS-Signature", "")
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

    return app
