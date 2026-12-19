"""PostgreSQL 16 + pgvector implementation of StorageProtocol (Phase 4/Production).

Install optional extra: `uv sync --extra postgres`.
Schema SQL lives at `src/nomad/storage/migrations/001_init.sql`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

from nomad.core.models import (
    ApprovalRequest,
    AuditEntry,
    BudgetUsage,
    EpisodicMemory,
    FileSnapshot,
    Message,
    PlanStep,
    RiskTier,
    SemanticMemory,
    SkillMetrics,
    SkillRecord,
    SkillStatus,
    TaintTag,
    Task,
    TaskBudget,
    TaskCheckpoint,
    TaskStatus,
    TraceEvent,
    TraceKind,
)

MIGRATION_PATH = Path(__file__).parent / "migrations" / "001_init.sql"


class PostgresStorageConfig:
    """Validated connection parameters for Postgres + pgvector deployment."""

    def __init__(self, dsn: str, *, min_pool_size: int = 2, max_pool_size: int = 10) -> None:
        if not dsn or not dsn.startswith(("postgres://", "postgresql://")):
            raise ValueError(f"Invalid Postgres DSN: {dsn!r}")
        self.dsn = dsn
        self.min_pool_size = min_pool_size
        self.max_pool_size = max_pool_size

    def load_migration_sql(self) -> str:
        return MIGRATION_PATH.read_text(encoding="utf-8")

    async def create_pool(self) -> Any:
        try:
            import asyncpg
        except ImportError as exc:
            raise RuntimeError(
                "asyncpg is not installed. Run `uv sync --extra postgres` to enable Postgres."
            ) from exc
        pool = await asyncpg.create_pool(
            dsn=self.dsn, min_size=self.min_pool_size, max_size=self.max_pool_size
        )
        async with pool.acquire() as conn:
            await conn.execute(self.load_migration_sql())
        return pool


def _vec_literal(vec: list[float] | None) -> str | None:
    if vec is None:
        return None
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def _parse_vec(raw: Any) -> list[float] | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        return [float(x) for x in raw]
    text = str(raw).strip().strip("[]")
    if not text:
        return []
    return [float(x) for x in text.split(",")]


def _json_loads(raw: Any) -> Any:
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


class PostgresStorage:
    """Full asyncpg repository conforming to StorageProtocol (supports pgvector embeddings)."""

    def __init__(self, dsn: str, *, pool: Any | None = None) -> None:
        self._config = PostgresStorageConfig(dsn)
        self._pool = pool

    async def init(self) -> None:
        if self._pool is None:
            self._pool = await self._config.create_pool()
        else:
            async with self._pool.acquire() as conn:
                await conn.execute(self._config.load_migration_sql())

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _req_pool(self) -> Any:
        if self._pool is None:
            raise RuntimeError("PostgresStorage.init() must be called before queries.")
        return self._pool

    # --- Tasks ---
    async def create_task(self, task: Task) -> Task:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tasks (
                    id, user_id, channel_id, channel_thread_id, goal,
                    success_criteria_json, status, dry_run, budget_json,
                    usage_json, plan_json, parent_task_id, error_reason,
                    result_summary, created_at, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
                """,
                task.id,
                task.user_id,
                task.channel_id,
                task.channel_thread_id,
                task.goal,
                json.dumps(task.success_criteria),
                task.status.value,
                task.dry_run,
                task.budget.model_dump_json(),
                task.usage.model_dump_json(),
                json.dumps([s.model_dump(mode="json") for s in task.plan]),
                task.parent_task_id,
                task.error_reason,
                task.result_summary,
                task.created_at,
                task.updated_at,
            )
        return task

    async def get_task(self, task_id: UUID) -> Task | None:
        async with self._req_pool().acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM tasks WHERE id = $1", task_id)
        return _row_to_task(row) if row else None

    async def update_task(self, task: Task) -> Task:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE tasks SET
                    status=$1, usage_json=$2, plan_json=$3,
                    error_reason=$4, result_summary=$5, updated_at=$6
                WHERE id=$7
                """,
                task.status.value,
                task.usage.model_dump_json(),
                json.dumps([s.model_dump(mode="json") for s in task.plan]),
                task.error_reason,
                task.result_summary,
                task.updated_at,
                task.id,
            )
        return task

    async def delete_task(self, task_id: UUID) -> bool:
        async with self._req_pool().acquire() as conn:
            res = await conn.execute("DELETE FROM tasks WHERE id=$1", task_id)
        return str(res).endswith(" 1")

    async def list_tasks(
        self,
        *,
        user_id: str | None = None,
        status: TaskStatus | None = None,
        limit: int = 50,
    ) -> list[Task]:
        clauses: list[str] = []
        args: list[Any] = []
        if user_id is not None:
            args.append(user_id)
            clauses.append(f"user_id = ${len(args)}")
        if status is not None:
            args.append(status.value)
            clauses.append(f"status = ${len(args)}")
        args.append(limit)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM tasks {where} ORDER BY created_at DESC LIMIT ${len(args)}"
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(sql, *args)
        return [_row_to_task(r) for r in rows]

    # --- Checkpoints ---
    async def save_checkpoint(self, checkpoint: TaskCheckpoint) -> TaskCheckpoint:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO checkpoints (
                    id, task_id, seq, status, plan_json, messages_json,
                    taint_state_json, usage_json, idempotency_keys_json, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                """,
                checkpoint.id,
                checkpoint.task_id,
                checkpoint.seq,
                checkpoint.status.value,
                json.dumps([s.model_dump(mode="json") for s in checkpoint.plan]),
                json.dumps([m.model_dump(mode="json") for m in checkpoint.messages]),
                json.dumps([t.model_dump(mode="json") for t in checkpoint.taint_state]),
                checkpoint.usage.model_dump_json(),
                json.dumps(checkpoint.idempotency_keys),
                checkpoint.created_at,
            )
        return checkpoint

    async def get_latest_checkpoint(self, task_id: UUID) -> TaskCheckpoint | None:
        async with self._req_pool().acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM checkpoints WHERE task_id = $1 ORDER BY seq DESC LIMIT 1",
                task_id,
            )
        return _row_to_checkpoint(row) if row else None

    async def list_checkpoints(self, task_id: UUID) -> list[TaskCheckpoint]:
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM checkpoints WHERE task_id = $1 ORDER BY seq ASC", task_id
            )
        return [_row_to_checkpoint(r) for r in rows]

    # --- Trace events ---
    async def append_trace(self, event: TraceEvent) -> TraceEvent:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO trace_events (
                    id, task_id, span_id, parent_span_id, seq, kind,
                    data_json, input_tokens, output_tokens, cost_usd, latency_ms, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                """,
                event.id,
                event.task_id,
                event.span_id,
                event.parent_span_id,
                event.seq,
                event.kind.value,
                json.dumps(event.data),
                event.input_tokens,
                event.output_tokens,
                event.cost_usd,
                event.latency_ms,
                event.created_at,
            )
        return event

    async def list_traces(self, task_id: UUID) -> list[TraceEvent]:
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM trace_events WHERE task_id = $1 ORDER BY seq ASC", task_id
            )
        return [_row_to_trace(r) for r in rows]

    async def next_trace_seq(self, task_id: UUID) -> int:
        async with self._req_pool().acquire() as conn:
            val = await conn.fetchval(
                "SELECT COALESCE(MAX(seq), -1) + 1 FROM trace_events WHERE task_id = $1",
                task_id,
            )
        return int(val or 0)

    # --- Append-only audit log ---
    async def append_audit(self, entry: AuditEntry) -> AuditEntry:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO audit_log (
                    seq, id, task_id, user_id, event_type,
                    payload_json, prev_hash, entry_hash, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                """,
                entry.seq,
                entry.id,
                entry.task_id,
                entry.user_id,
                entry.event_type,
                json.dumps(entry.payload, sort_keys=True),
                entry.prev_hash,
                entry.entry_hash,
                entry.created_at,
            )
        return entry

    async def get_last_audit(self) -> AuditEntry | None:
        async with self._req_pool().acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM audit_log ORDER BY seq DESC LIMIT 1")
        return _row_to_audit(row) if row else None

    async def list_audit(
        self, *, task_id: UUID | None = None, limit: int = 500
    ) -> list[AuditEntry]:
        async with self._req_pool().acquire() as conn:
            if task_id is not None:
                rows = await conn.fetch(
                    "SELECT * FROM audit_log WHERE task_id=$1 ORDER BY seq ASC LIMIT $2",
                    task_id,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    "SELECT * FROM audit_log ORDER BY seq ASC LIMIT $1", limit
                )
        return [_row_to_audit(r) for r in rows]

    # --- Approvals ---
    async def create_approval(self, req: ApprovalRequest) -> ApprovalRequest:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO approvals (
                    id, task_id, policy_decision_id, user_id, channel_id,
                    tool_name, summary, args_preview_json, risk_tier,
                    taint_context_json, status, scope, decided_by, decided_at, expires_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
                """,
                req.id,
                req.task_id,
                req.policy_decision_id,
                req.user_id,
                req.channel_id,
                req.tool_name,
                req.summary,
                json.dumps(req.args_preview),
                req.risk_tier.value,
                json.dumps([t.model_dump(mode="json") for t in req.taint_context]),
                req.status,
                req.scope,
                req.decided_by,
                req.decided_at,
                req.expires_at,
            )
        return req

    async def update_approval(self, req: ApprovalRequest) -> ApprovalRequest:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                "UPDATE approvals SET status=$1, scope=$2, decided_by=$3, "
                "decided_at=$4 WHERE id=$5",
                req.status,
                req.scope,
                req.decided_by,
                req.decided_at,
                req.id,
            )
        return req

    async def list_approvals(
        self, *, task_id: UUID | None = None, status: str | None = None
    ) -> list[ApprovalRequest]:
        clauses: list[str] = []
        args: list[Any] = []
        if task_id is not None:
            args.append(task_id)
            clauses.append(f"task_id = ${len(args)}")
        if status is not None:
            args.append(status)
            clauses.append(f"status = ${len(args)}")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM approvals {where} ORDER BY expires_at DESC", *args
            )
        return [_row_to_approval(r) for r in rows]

    # --- File snapshots ---
    async def create_snapshot(self, snapshot: FileSnapshot) -> FileSnapshot:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO file_snapshots (
                    id, task_id, step_seq, path, existed_before,
                    backup_blob_path, sha256_before, sha256_after, reverted, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                """,
                snapshot.id,
                snapshot.task_id,
                snapshot.step_seq,
                snapshot.path,
                snapshot.existed_before,
                snapshot.backup_blob_path,
                snapshot.sha256_before,
                snapshot.sha256_after,
                snapshot.reverted,
                snapshot.created_at,
            )
        return snapshot

    async def update_snapshot(self, snapshot: FileSnapshot) -> FileSnapshot:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                "UPDATE file_snapshots SET sha256_after=$1, reverted=$2 WHERE id=$3",
                snapshot.sha256_after,
                snapshot.reverted,
                snapshot.id,
            )
        return snapshot

    async def list_snapshots(self, task_id: UUID) -> list[FileSnapshot]:
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM file_snapshots WHERE task_id=$1 ORDER BY step_seq DESC",
                task_id,
            )
        return [_row_to_snapshot(r) for r in rows]

    # --- Episodic memory ---
    async def create_episodic(self, mem: EpisodicMemory) -> EpisodicMemory:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO episodic_memories (
                    id, user_id, task_id, summary, key_events_json, outcome,
                    embedding, importance, consolidated_into, access_count,
                    last_accessed_at, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7::vector,$8,$9,$10,$11,$12)
                """,
                mem.id,
                mem.user_id,
                mem.task_id,
                mem.summary,
                json.dumps(mem.key_events),
                mem.outcome,
                _vec_literal(mem.embedding),
                mem.importance,
                mem.consolidated_into,
                mem.access_count,
                mem.last_accessed_at,
                mem.created_at,
            )
        return mem

    async def update_episodic(self, mem: EpisodicMemory) -> EpisodicMemory:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE episodic_memories SET
                    summary=$1, importance=$2, consolidated_into=$3,
                    access_count=$4, last_accessed_at=$5
                WHERE id=$6 AND user_id=$7
                """,
                mem.summary,
                mem.importance,
                mem.consolidated_into,
                mem.access_count,
                mem.last_accessed_at,
                mem.id,
                mem.user_id,
            )
        return mem

    async def delete_episodic(self, user_id: str, mem_id: UUID) -> bool:
        async with self._req_pool().acquire() as conn:
            res = await conn.execute(
                "DELETE FROM episodic_memories WHERE id=$1 AND user_id=$2", mem_id, user_id
            )
        return str(res).endswith(" 1")

    async def list_episodic(
        self, *, user_id: str, include_consolidated: bool = False, limit: int = 200
    ) -> list[EpisodicMemory]:
        clause = "" if include_consolidated else "AND consolidated_into IS NULL"
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM episodic_memories WHERE user_id=$1 {clause} "
                "ORDER BY created_at DESC LIMIT $2",
                user_id,
                limit,
            )
        return [_row_to_episodic(r) for r in rows]

    # --- Semantic memory ---
    async def create_semantic(self, mem: SemanticMemory) -> SemanticMemory:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO semantic_memories (
                    id, user_id, subject, predicate, object_value, confidence,
                    provenance_task_id, provenance_excerpt, embedding, status,
                    superseded_by, valid_from, valid_until, last_accessed_at, created_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::vector,$10,$11,$12,$13,$14,$15)
                """,
                mem.id,
                mem.user_id,
                mem.subject,
                mem.predicate,
                mem.object_value,
                mem.confidence,
                mem.provenance_task_id,
                mem.provenance_excerpt,
                _vec_literal(mem.embedding),
                mem.status,
                mem.superseded_by,
                mem.valid_from,
                mem.valid_until,
                mem.last_accessed_at,
                mem.created_at,
            )
        return mem

    async def get_semantic(self, user_id: str, mem_id: UUID) -> SemanticMemory | None:
        async with self._req_pool().acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM semantic_memories WHERE id=$1 AND user_id=$2", mem_id, user_id
            )
        return _row_to_semantic(row) if row else None

    async def update_semantic(self, mem: SemanticMemory) -> SemanticMemory:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                UPDATE semantic_memories SET
                    object_value=$1, confidence=$2, embedding=$3::vector,
                    status=$4, superseded_by=$5, valid_until=$6, last_accessed_at=$7
                WHERE id=$8 AND user_id=$9
                """,
                mem.object_value,
                mem.confidence,
                _vec_literal(mem.embedding),
                mem.status,
                mem.superseded_by,
                mem.valid_until,
                mem.last_accessed_at,
                mem.id,
                mem.user_id,
            )
        return mem

    async def delete_semantic(self, user_id: str, mem_id: UUID) -> bool:
        async with self._req_pool().acquire() as conn:
            res = await conn.execute(
                "DELETE FROM semantic_memories WHERE id=$1 AND user_id=$2", mem_id, user_id
            )
        return str(res).endswith(" 1")

    async def list_semantic(
        self, *, user_id: str, status: str | None = "active", limit: int = 500
    ) -> list[SemanticMemory]:
        async with self._req_pool().acquire() as conn:
            if status is not None:
                rows = await conn.fetch(
                    "SELECT * FROM semantic_memories WHERE user_id=$1 AND status=$2 "
                    "ORDER BY created_at DESC LIMIT $3",
                    user_id,
                    status,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    "SELECT * FROM semantic_memories WHERE user_id=$1 "
                    "ORDER BY created_at DESC LIMIT $2",
                    user_id,
                    limit,
                )
        return [_row_to_semantic(r) for r in rows]

    async def purge_user_memories(self, user_id: str) -> tuple[int, int]:
        async with self._req_pool().acquire() as conn:
            ep = await conn.execute("DELETE FROM episodic_memories WHERE user_id=$1", user_id)
            sem = await conn.execute("DELETE FROM semantic_memories WHERE user_id=$1", user_id)
        return int(str(ep).split()[-1]), int(str(sem).split()[-1])

    # --- Skills ---
    async def upsert_skill(self, skill: SkillRecord) -> SkillRecord:
        async with self._req_pool().acquire() as conn:
            await conn.execute(
                """
                INSERT INTO skills (
                    id, slug, version, status, file_path, content_hash,
                    trigger_description, required_tools_json, parameters_json,
                    source_task_id, parent_version, verification_score,
                    metrics_json, embedding, created_at, updated_at
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14::vector,$15,$16)
                ON CONFLICT(slug, version) DO UPDATE SET
                    status=EXCLUDED.status,
                    file_path=EXCLUDED.file_path,
                    content_hash=EXCLUDED.content_hash,
                    trigger_description=EXCLUDED.trigger_description,
                    required_tools_json=EXCLUDED.required_tools_json,
                    parameters_json=EXCLUDED.parameters_json,
                    parent_version=EXCLUDED.parent_version,
                    verification_score=EXCLUDED.verification_score,
                    metrics_json=EXCLUDED.metrics_json,
                    embedding=EXCLUDED.embedding,
                    updated_at=EXCLUDED.updated_at
                """,
                skill.id,
                skill.slug,
                skill.version,
                skill.status.value,
                skill.file_path,
                skill.content_hash,
                skill.trigger_description,
                json.dumps(skill.required_tools),
                json.dumps(skill.parameters),
                skill.source_task_id,
                skill.parent_version,
                skill.verification_score,
                skill.metrics.model_dump_json(),
                _vec_literal(skill.embedding),
                skill.created_at,
                skill.updated_at,
            )
        return skill

    async def get_skill(self, slug: str, version: str) -> SkillRecord | None:
        async with self._req_pool().acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM skills WHERE slug=$1 AND version=$2", slug, version
            )
        return _row_to_skill(row) if row else None

    async def list_skills(
        self, *, slug: str | None = None, status: SkillStatus | None = None
    ) -> list[SkillRecord]:
        clauses: list[str] = []
        args: list[Any] = []
        if slug is not None:
            args.append(slug)
            clauses.append(f"slug = ${len(args)}")
        if status is not None:
            args.append(status.value)
            clauses.append(f"status = ${len(args)}")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        async with self._req_pool().acquire() as conn:
            rows = await conn.fetch(
                f"SELECT * FROM skills {where} ORDER BY slug ASC, updated_at DESC", *args
            )
        return [_row_to_skill(r) for r in rows]

    async def delete_skill(self, slug: str, version: str) -> bool:
        async with self._req_pool().acquire() as conn:
            res = await conn.execute(
                "DELETE FROM skills WHERE slug=$1 AND version=$2", slug, version
            )
        return str(res).endswith(" 1")


def _row_to_task(row: Any) -> Task:
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        channel_id=row["channel_id"],
        channel_thread_id=row["channel_thread_id"],
        goal=row["goal"],
        success_criteria=list(_json_loads(row["success_criteria_json"])),
        status=TaskStatus(row["status"]),
        dry_run=bool(row["dry_run"]),
        budget=TaskBudget.model_validate(_json_loads(row["budget_json"])),
        usage=BudgetUsage.model_validate(_json_loads(row["usage_json"])),
        plan=[PlanStep.model_validate(s) for s in _json_loads(row["plan_json"])],
        parent_task_id=row["parent_task_id"],
        error_reason=row["error_reason"],
        result_summary=row["result_summary"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_checkpoint(row: Any) -> TaskCheckpoint:
    return TaskCheckpoint(
        id=row["id"],
        task_id=row["task_id"],
        seq=int(row["seq"]),
        status=TaskStatus(row["status"]),
        plan=[PlanStep.model_validate(s) for s in _json_loads(row["plan_json"])],
        messages=[Message.model_validate(m) for m in _json_loads(row["messages_json"])],
        taint_state=[TaintTag.model_validate(t) for t in _json_loads(row["taint_state_json"])],
        usage=BudgetUsage.model_validate(_json_loads(row["usage_json"])),
        idempotency_keys=list(_json_loads(row["idempotency_keys_json"])),
        created_at=row["created_at"],
    )


def _row_to_trace(row: Any) -> TraceEvent:
    return TraceEvent(
        id=row["id"],
        task_id=row["task_id"],
        span_id=row["span_id"],
        parent_span_id=row["parent_span_id"],
        seq=int(row["seq"]),
        kind=TraceKind(row["kind"]),
        data=dict(_json_loads(row["data_json"])),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        cost_usd=float(row["cost_usd"]),
        latency_ms=float(row["latency_ms"]),
        created_at=row["created_at"],
    )


def _row_to_audit(row: Any) -> AuditEntry:
    return AuditEntry(
        seq=int(row["seq"]),
        id=row["id"],
        task_id=row["task_id"],
        user_id=row["user_id"],
        event_type=row["event_type"],
        payload=dict(_json_loads(row["payload_json"])),
        prev_hash=row["prev_hash"],
        entry_hash=row["entry_hash"],
        created_at=row["created_at"],
    )


def _row_to_approval(row: Any) -> ApprovalRequest:
    return ApprovalRequest(
        id=row["id"],
        task_id=row["task_id"],
        policy_decision_id=row["policy_decision_id"],
        user_id=row["user_id"],
        channel_id=row["channel_id"],
        tool_name=row["tool_name"],
        summary=row["summary"],
        args_preview=dict(_json_loads(row["args_preview_json"])),
        risk_tier=RiskTier(row["risk_tier"]),
        taint_context=[TaintTag.model_validate(t) for t in _json_loads(row["taint_context_json"])],
        status=row["status"],
        scope=row["scope"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        expires_at=row["expires_at"],
    )


def _row_to_snapshot(row: Any) -> FileSnapshot:
    return FileSnapshot(
        id=row["id"],
        task_id=row["task_id"],
        step_seq=int(row["step_seq"]),
        path=row["path"],
        existed_before=bool(row["existed_before"]),
        backup_blob_path=row["backup_blob_path"],
        sha256_before=row["sha256_before"],
        sha256_after=row["sha256_after"],
        reverted=bool(row["reverted"]),
        created_at=row["created_at"],
    )


def _row_to_episodic(row: Any) -> EpisodicMemory:
    return EpisodicMemory(
        id=row["id"],
        user_id=row["user_id"],
        task_id=row["task_id"],
        summary=row["summary"],
        key_events=list(_json_loads(row["key_events_json"])),
        outcome=row["outcome"],
        embedding=_parse_vec(row["embedding"]),
        importance=float(row["importance"]),
        consolidated_into=row["consolidated_into"],
        access_count=int(row["access_count"]),
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
    )


def _row_to_semantic(row: Any) -> SemanticMemory:
    return SemanticMemory(
        id=row["id"],
        user_id=row["user_id"],
        subject=row["subject"],
        predicate=row["predicate"],
        object_value=row["object_value"],
        confidence=float(row["confidence"]),
        provenance_task_id=row["provenance_task_id"],
        provenance_excerpt=row["provenance_excerpt"],
        embedding=_parse_vec(row["embedding"]),
        status=row["status"],
        superseded_by=row["superseded_by"],
        valid_from=row["valid_from"],
        valid_until=row["valid_until"],
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
    )


def _row_to_skill(row: Any) -> SkillRecord:
    return SkillRecord(
        id=row["id"],
        slug=row["slug"],
        version=row["version"],
        status=SkillStatus(row["status"]),
        file_path=row["file_path"],
        content_hash=row["content_hash"],
        trigger_description=row["trigger_description"],
        required_tools=list(_json_loads(row["required_tools_json"])),
        parameters=dict(_json_loads(row["parameters_json"])),
        source_task_id=row["source_task_id"],
        parent_version=row["parent_version"],
        verification_score=(
            float(row["verification_score"]) if row["verification_score"] is not None else None
        ),
        metrics=SkillMetrics.model_validate(_json_loads(row["metrics_json"])),
        embedding=_parse_vec(row["embedding"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
