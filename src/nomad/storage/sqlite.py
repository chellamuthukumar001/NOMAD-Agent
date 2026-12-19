"""SQLite WAL storage backend for zero-dependency local dev and Phase 1-3."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from uuid import UUID

from nomad.core.errors import StorageError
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

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    channel_thread_id TEXT,
    goal TEXT NOT NULL,
    success_criteria_json TEXT NOT NULL,
    status TEXT NOT NULL,
    dry_run INTEGER NOT NULL,
    budget_json TEXT NOT NULL,
    usage_json TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    parent_task_id TEXT,
    error_reason TEXT,
    result_summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_status ON tasks(user_id, status);
CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at DESC);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    status TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    messages_json TEXT NOT NULL,
    taint_state_json TEXT NOT NULL,
    usage_json TEXT NOT NULL,
    idempotency_keys_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(task_id, seq),
    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_task_seq ON checkpoints(task_id, seq DESC);

CREATE TABLE IF NOT EXISTS trace_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_span_id TEXT,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    data_json TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    latency_ms REAL NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(task_id, seq),
    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_traces_task_seq ON trace_events(task_id, seq ASC);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    task_id TEXT,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_task ON audit_log(task_id, seq ASC);

CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: UPDATE is forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only: DELETE is forbidden');
END;

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    policy_decision_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    summary TEXT NOT NULL,
    args_preview_json TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    taint_context_json TEXT NOT NULL,
    status TEXT NOT NULL,
    scope TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    expires_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_approvals_task ON approvals(task_id);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);

CREATE TABLE IF NOT EXISTS file_snapshots (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    step_seq INTEGER NOT NULL,
    path TEXT NOT NULL,
    existed_before INTEGER NOT NULL,
    backup_blob_path TEXT,
    sha256_before TEXT,
    sha256_after TEXT,
    reverted INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_snapshots_task_step ON file_snapshots(task_id, step_seq DESC);

CREATE TABLE IF NOT EXISTS episodic_memories (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    task_id TEXT,
    summary TEXT NOT NULL,
    key_events_json TEXT NOT NULL,
    outcome TEXT NOT NULL,
    embedding_json TEXT,
    importance REAL NOT NULL,
    consolidated_into TEXT,
    access_count INTEGER NOT NULL,
    last_accessed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_episodic_user ON episodic_memories(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS semantic_memories (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    confidence REAL NOT NULL,
    provenance_task_id TEXT,
    provenance_excerpt TEXT NOT NULL,
    embedding_json TEXT,
    status TEXT NOT NULL,
    superseded_by TEXT,
    valid_from TEXT NOT NULL,
    valid_until TEXT,
    last_accessed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_semantic_user_status ON semantic_memories(user_id, status);
CREATE INDEX IF NOT EXISTS idx_semantic_spo ON semantic_memories(user_id, subject, predicate);

CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    version TEXT NOT NULL,
    status TEXT NOT NULL,
    file_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    trigger_description TEXT NOT NULL,
    required_tools_json TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    source_task_id TEXT,
    parent_version TEXT,
    verification_score REAL,
    metrics_json TEXT NOT NULL,
    embedding_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(slug, version)
);

CREATE INDEX IF NOT EXISTS idx_skills_status ON skills(status);
"""


class SQLiteStorage:
    """Thread-safe SQLite WAL repository conforming to StorageProtocol."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path != ":memory:":
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self._db_path, check_same_thread=False, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            self._conn = conn
        return self._conn

    async def init(self) -> None:
        await asyncio.to_thread(self._init_sync)

    def _init_sync(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.executescript(_SCHEMA)
            conn.commit()

    async def close(self) -> None:
        await asyncio.to_thread(self._close_sync)

    def _close_sync(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # --- Tasks ---
    async def create_task(self, task: Task) -> Task:
        return await asyncio.to_thread(self._create_task_sync, task)

    def _create_task_sync(self, task: Task) -> Task:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, user_id, channel_id, channel_thread_id, goal,
                        success_criteria_json, status, dry_run, budget_json,
                        usage_json, plan_json, parent_task_id, error_reason,
                        result_summary, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(task.id),
                        task.user_id,
                        task.channel_id,
                        task.channel_thread_id,
                        task.goal,
                        json.dumps(task.success_criteria),
                        task.status.value,
                        int(task.dry_run),
                        task.budget.model_dump_json(),
                        task.usage.model_dump_json(),
                        json.dumps([step.model_dump(mode="json") for step in task.plan]),
                        str(task.parent_task_id) if task.parent_task_id else None,
                        task.error_reason,
                        task.result_summary,
                        task.created_at.isoformat(),
                        task.updated_at.isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise StorageError(f"Task {task.id} already exists: {exc}") from exc
        return task

    async def get_task(self, task_id: UUID) -> Task | None:
        return await asyncio.to_thread(self._get_task_sync, task_id)

    def _get_task_sync(self, task_id: UUID) -> Task | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (str(task_id),)).fetchone()
        return _row_to_task(row) if row is not None else None

    async def update_task(self, task: Task) -> Task:
        return await asyncio.to_thread(self._update_task_sync, task)

    def _update_task_sync(self, task: Task) -> Task:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                """
                UPDATE tasks SET
                    status = ?,
                    usage_json = ?,
                    plan_json = ?,
                    error_reason = ?,
                    result_summary = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    task.status.value,
                    task.usage.model_dump_json(),
                    json.dumps([step.model_dump(mode="json") for step in task.plan]),
                    task.error_reason,
                    task.result_summary,
                    task.updated_at.isoformat(),
                    str(task.id),
                ),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise StorageError(f"Task {task.id} not found for update")
        return task

    async def delete_task(self, task_id: UUID) -> bool:
        return await asyncio.to_thread(self._delete_task_sync, task_id)

    def _delete_task_sync(self, task_id: UUID) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (str(task_id),))
            conn.commit()
            return cur.rowcount > 0

    async def list_tasks(
        self,
        *,
        user_id: str | None = None,
        status: TaskStatus | None = None,
        limit: int = 50,
    ) -> list[Task]:
        return await asyncio.to_thread(self._list_tasks_sync, user_id, status, limit)

    def _list_tasks_sync(
        self,
        user_id: str | None,
        status: TaskStatus | None,
        limit: int,
    ) -> list[Task]:
        clauses: list[str] = []
        params: list[object] = []
        if user_id is not None:
            clauses.append("user_id = ?")
            params.append(user_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM tasks {where} ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            conn = self._connect()
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [_row_to_task(row) for row in rows]

    # --- Checkpoints ---
    async def save_checkpoint(self, checkpoint: TaskCheckpoint) -> TaskCheckpoint:
        return await asyncio.to_thread(self._save_checkpoint_sync, checkpoint)

    def _save_checkpoint_sync(self, checkpoint: TaskCheckpoint) -> TaskCheckpoint:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO checkpoints (
                        id, task_id, seq, status, plan_json, messages_json,
                        taint_state_json, usage_json, idempotency_keys_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(checkpoint.id),
                        str(checkpoint.task_id),
                        checkpoint.seq,
                        checkpoint.status.value,
                        json.dumps([s.model_dump(mode="json") for s in checkpoint.plan]),
                        json.dumps([m.model_dump(mode="json") for m in checkpoint.messages]),
                        json.dumps([t.model_dump(mode="json") for t in checkpoint.taint_state]),
                        checkpoint.usage.model_dump_json(),
                        json.dumps(checkpoint.idempotency_keys),
                        checkpoint.created_at.isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise StorageError(
                    f"Checkpoint seq {checkpoint.seq} for task {checkpoint.task_id} failed: {exc}"
                ) from exc
        return checkpoint

    async def get_latest_checkpoint(self, task_id: UUID) -> TaskCheckpoint | None:
        return await asyncio.to_thread(self._get_latest_checkpoint_sync, task_id)

    def _get_latest_checkpoint_sync(self, task_id: UUID) -> TaskCheckpoint | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM checkpoints WHERE task_id = ? ORDER BY seq DESC LIMIT 1",
                (str(task_id),),
            ).fetchone()
        return _row_to_checkpoint(row) if row is not None else None

    async def list_checkpoints(self, task_id: UUID) -> list[TaskCheckpoint]:
        return await asyncio.to_thread(self._list_checkpoints_sync, task_id)

    def _list_checkpoints_sync(self, task_id: UUID) -> list[TaskCheckpoint]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT * FROM checkpoints WHERE task_id = ? ORDER BY seq ASC",
                (str(task_id),),
            ).fetchall()
        return [_row_to_checkpoint(row) for row in rows]

    # --- Trace events ---
    async def append_trace(self, event: TraceEvent) -> TraceEvent:
        return await asyncio.to_thread(self._append_trace_sync, event)

    def _append_trace_sync(self, event: TraceEvent) -> TraceEvent:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO trace_events (
                        id, task_id, span_id, parent_span_id, seq, kind,
                        data_json, input_tokens, output_tokens, cost_usd,
                        latency_ms, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(event.id),
                        str(event.task_id),
                        event.span_id,
                        event.parent_span_id,
                        event.seq,
                        event.kind.value,
                        json.dumps(event.data),
                        event.input_tokens,
                        event.output_tokens,
                        event.cost_usd,
                        event.latency_ms,
                        event.created_at.isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise StorageError(
                    f"Trace seq {event.seq} for task {event.task_id} failed: {exc}"
                ) from exc
        return event

    async def list_traces(self, task_id: UUID) -> list[TraceEvent]:
        return await asyncio.to_thread(self._list_traces_sync, task_id)

    def _list_traces_sync(self, task_id: UUID) -> list[TraceEvent]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT * FROM trace_events WHERE task_id = ? ORDER BY seq ASC",
                (str(task_id),),
            ).fetchall()
        return [_row_to_trace(row) for row in rows]

    async def next_trace_seq(self, task_id: UUID) -> int:
        return await asyncio.to_thread(self._next_trace_seq_sync, task_id)

    def _next_trace_seq_sync(self, task_id: UUID) -> int:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), -1) + 1 AS next_seq FROM trace_events WHERE task_id = ?",
                (str(task_id),),
            ).fetchone()
        return int(row["next_seq"]) if row is not None else 0

    # --- Append-only audit log ---
    async def append_audit(self, entry: AuditEntry) -> AuditEntry:
        return await asyncio.to_thread(self._append_audit_sync, entry)

    def _append_audit_sync(self, entry: AuditEntry) -> AuditEntry:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO audit_log (
                        seq, id, task_id, user_id, event_type,
                        payload_json, prev_hash, entry_hash, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.seq,
                        str(entry.id),
                        str(entry.task_id) if entry.task_id else None,
                        entry.user_id,
                        entry.event_type,
                        json.dumps(entry.payload, sort_keys=True),
                        entry.prev_hash,
                        entry.entry_hash,
                        entry.created_at.isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise StorageError(f"Audit append failed for seq {entry.seq}: {exc}") from exc
        return entry

    async def get_last_audit(self) -> AuditEntry | None:
        return await asyncio.to_thread(self._get_last_audit_sync)

    def _get_last_audit_sync(self) -> AuditEntry | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT * FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        return _row_to_audit(row) if row is not None else None

    async def list_audit(
        self, *, task_id: UUID | None = None, limit: int = 500
    ) -> list[AuditEntry]:
        return await asyncio.to_thread(self._list_audit_sync, task_id, limit)

    def _list_audit_sync(self, task_id: UUID | None, limit: int) -> list[AuditEntry]:
        with self._lock:
            conn = self._connect()
            if task_id is not None:
                rows = conn.execute(
                    "SELECT * FROM audit_log WHERE task_id = ? ORDER BY seq ASC LIMIT ?",
                    (str(task_id), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_log ORDER BY seq ASC LIMIT ?", (limit,)
                ).fetchall()
        return [_row_to_audit(row) for row in rows]

    # --- Approvals ---
    async def create_approval(self, req: ApprovalRequest) -> ApprovalRequest:
        return await asyncio.to_thread(self._create_approval_sync, req)

    def _create_approval_sync(self, req: ApprovalRequest) -> ApprovalRequest:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO approvals (
                    id, task_id, policy_decision_id, user_id, channel_id,
                    tool_name, summary, args_preview_json, risk_tier,
                    taint_context_json, status, scope, decided_by, decided_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(req.id),
                    str(req.task_id),
                    str(req.policy_decision_id),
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
                    req.decided_at.isoformat() if req.decided_at else None,
                    req.expires_at.isoformat(),
                ),
            )
            conn.commit()
        return req

    async def update_approval(self, req: ApprovalRequest) -> ApprovalRequest:
        return await asyncio.to_thread(self._update_approval_sync, req)

    def _update_approval_sync(self, req: ApprovalRequest) -> ApprovalRequest:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                """
                UPDATE approvals SET
                    status = ?,
                    scope = ?,
                    decided_by = ?,
                    decided_at = ?
                WHERE id = ?
                """,
                (
                    req.status,
                    req.scope,
                    req.decided_by,
                    req.decided_at.isoformat() if req.decided_at else None,
                    str(req.id),
                ),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise StorageError(f"Approval {req.id} not found for update")
        return req

    async def list_approvals(
        self, *, task_id: UUID | None = None, status: str | None = None
    ) -> list[ApprovalRequest]:
        return await asyncio.to_thread(self._list_approvals_sync, task_id, status)

    def _list_approvals_sync(
        self, task_id: UUID | None, status: str | None
    ) -> list[ApprovalRequest]:
        clauses: list[str] = []
        params: list[object] = []
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(str(task_id))
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                f"SELECT * FROM approvals {where} ORDER BY expires_at DESC", tuple(params)
            ).fetchall()
        return [_row_to_approval(row) for row in rows]

    # --- File snapshots (undo) ---
    async def create_snapshot(self, snapshot: FileSnapshot) -> FileSnapshot:
        return await asyncio.to_thread(self._create_snapshot_sync, snapshot)

    def _create_snapshot_sync(self, snapshot: FileSnapshot) -> FileSnapshot:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO file_snapshots (
                    id, task_id, step_seq, path, existed_before,
                    backup_blob_path, sha256_before, sha256_after, reverted, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(snapshot.id),
                    str(snapshot.task_id),
                    snapshot.step_seq,
                    snapshot.path,
                    int(snapshot.existed_before),
                    snapshot.backup_blob_path,
                    snapshot.sha256_before,
                    snapshot.sha256_after,
                    int(snapshot.reverted),
                    snapshot.created_at.isoformat(),
                ),
            )
            conn.commit()
        return snapshot

    async def update_snapshot(self, snapshot: FileSnapshot) -> FileSnapshot:
        return await asyncio.to_thread(self._update_snapshot_sync, snapshot)

    def _update_snapshot_sync(self, snapshot: FileSnapshot) -> FileSnapshot:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                """
                UPDATE file_snapshots SET sha256_after = ?, reverted = ? WHERE id = ?
                """,
                (snapshot.sha256_after, int(snapshot.reverted), str(snapshot.id)),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise StorageError(f"Snapshot {snapshot.id} not found for update")
        return snapshot

    async def list_snapshots(self, task_id: UUID) -> list[FileSnapshot]:
        return await asyncio.to_thread(self._list_snapshots_sync, task_id)

    def _list_snapshots_sync(self, task_id: UUID) -> list[FileSnapshot]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT * FROM file_snapshots WHERE task_id = ? ORDER BY step_seq DESC, rowid DESC",
                (str(task_id),),
            ).fetchall()
        return [_row_to_snapshot(row) for row in rows]

    # --- Episodic memory ---
    async def create_episodic(self, mem: EpisodicMemory) -> EpisodicMemory:
        return await asyncio.to_thread(self._create_episodic_sync, mem)

    def _create_episodic_sync(self, mem: EpisodicMemory) -> EpisodicMemory:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO episodic_memories (
                    id, user_id, task_id, summary, key_events_json, outcome,
                    embedding_json, importance, consolidated_into, access_count,
                    last_accessed_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(mem.id),
                    mem.user_id,
                    str(mem.task_id) if mem.task_id else None,
                    mem.summary,
                    json.dumps(mem.key_events),
                    mem.outcome,
                    json.dumps(mem.embedding) if mem.embedding is not None else None,
                    mem.importance,
                    str(mem.consolidated_into) if mem.consolidated_into else None,
                    mem.access_count,
                    mem.last_accessed_at.isoformat() if mem.last_accessed_at else None,
                    mem.created_at.isoformat(),
                ),
            )
            conn.commit()
        return mem

    async def update_episodic(self, mem: EpisodicMemory) -> EpisodicMemory:
        return await asyncio.to_thread(self._update_episodic_sync, mem)

    def _update_episodic_sync(self, mem: EpisodicMemory) -> EpisodicMemory:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                UPDATE episodic_memories SET
                    summary = ?, importance = ?, consolidated_into = ?,
                    access_count = ?, last_accessed_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    mem.summary,
                    mem.importance,
                    str(mem.consolidated_into) if mem.consolidated_into else None,
                    mem.access_count,
                    mem.last_accessed_at.isoformat() if mem.last_accessed_at else None,
                    str(mem.id),
                    mem.user_id,
                ),
            )
            conn.commit()
        return mem

    async def delete_episodic(self, user_id: str, mem_id: UUID) -> bool:
        return await asyncio.to_thread(self._delete_episodic_sync, user_id, mem_id)

    def _delete_episodic_sync(self, user_id: str, mem_id: UUID) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM episodic_memories WHERE id = ? AND user_id = ?",
                (str(mem_id), user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    async def list_episodic(
        self, *, user_id: str, include_consolidated: bool = False, limit: int = 200
    ) -> list[EpisodicMemory]:
        return await asyncio.to_thread(
            self._list_episodic_sync, user_id, include_consolidated, limit
        )

    def _list_episodic_sync(
        self, user_id: str, include_consolidated: bool, limit: int
    ) -> list[EpisodicMemory]:
        clause = "" if include_consolidated else "AND consolidated_into IS NULL"
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                f"SELECT * FROM episodic_memories WHERE user_id = ? {clause} "
                "ORDER BY created_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [_row_to_episodic(row) for row in rows]

    # --- Semantic memory ---
    async def create_semantic(self, mem: SemanticMemory) -> SemanticMemory:
        return await asyncio.to_thread(self._create_semantic_sync, mem)

    def _create_semantic_sync(self, mem: SemanticMemory) -> SemanticMemory:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO semantic_memories (
                    id, user_id, subject, predicate, object_value, confidence,
                    provenance_task_id, provenance_excerpt, embedding_json,
                    status, superseded_by, valid_from, valid_until,
                    last_accessed_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(mem.id),
                    mem.user_id,
                    mem.subject,
                    mem.predicate,
                    mem.object_value,
                    mem.confidence,
                    str(mem.provenance_task_id) if mem.provenance_task_id else None,
                    mem.provenance_excerpt,
                    json.dumps(mem.embedding) if mem.embedding is not None else None,
                    mem.status,
                    str(mem.superseded_by) if mem.superseded_by else None,
                    mem.valid_from.isoformat(),
                    mem.valid_until.isoformat() if mem.valid_until else None,
                    mem.last_accessed_at.isoformat() if mem.last_accessed_at else None,
                    mem.created_at.isoformat(),
                ),
            )
            conn.commit()
        return mem

    async def get_semantic(self, user_id: str, mem_id: UUID) -> SemanticMemory | None:
        return await asyncio.to_thread(self._get_semantic_sync, user_id, mem_id)

    def _get_semantic_sync(self, user_id: str, mem_id: UUID) -> SemanticMemory | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM semantic_memories WHERE id = ? AND user_id = ?",
                (str(mem_id), user_id),
            ).fetchone()
        return _row_to_semantic(row) if row is not None else None

    async def update_semantic(self, mem: SemanticMemory) -> SemanticMemory:
        return await asyncio.to_thread(self._update_semantic_sync, mem)

    def _update_semantic_sync(self, mem: SemanticMemory) -> SemanticMemory:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                UPDATE semantic_memories SET
                    object_value = ?, confidence = ?, embedding_json = ?,
                    status = ?, superseded_by = ?, valid_until = ?, last_accessed_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    mem.object_value,
                    mem.confidence,
                    json.dumps(mem.embedding) if mem.embedding is not None else None,
                    mem.status,
                    str(mem.superseded_by) if mem.superseded_by else None,
                    mem.valid_until.isoformat() if mem.valid_until else None,
                    mem.last_accessed_at.isoformat() if mem.last_accessed_at else None,
                    str(mem.id),
                    mem.user_id,
                ),
            )
            conn.commit()
        return mem

    async def delete_semantic(self, user_id: str, mem_id: UUID) -> bool:
        return await asyncio.to_thread(self._delete_semantic_sync, user_id, mem_id)

    def _delete_semantic_sync(self, user_id: str, mem_id: UUID) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM semantic_memories WHERE id = ? AND user_id = ?",
                (str(mem_id), user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    async def list_semantic(
        self, *, user_id: str, status: str | None = "active", limit: int = 500
    ) -> list[SemanticMemory]:
        return await asyncio.to_thread(self._list_semantic_sync, user_id, status, limit)

    def _list_semantic_sync(
        self, user_id: str, status: str | None, limit: int
    ) -> list[SemanticMemory]:
        with self._lock:
            conn = self._connect()
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM semantic_memories WHERE user_id = ? AND status = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (user_id, status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM semantic_memories WHERE user_id = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
        return [_row_to_semantic(row) for row in rows]

    async def purge_user_memories(self, user_id: str) -> tuple[int, int]:
        return await asyncio.to_thread(self._purge_user_memories_sync, user_id)

    def _purge_user_memories_sync(self, user_id: str) -> tuple[int, int]:
        with self._lock:
            conn = self._connect()
            ep = conn.execute(
                "DELETE FROM episodic_memories WHERE user_id = ?", (user_id,)
            ).rowcount
            sem = conn.execute(
                "DELETE FROM semantic_memories WHERE user_id = ?", (user_id,)
            ).rowcount
            conn.commit()
        return int(ep), int(sem)

    # --- Skills ---
    async def upsert_skill(self, skill: SkillRecord) -> SkillRecord:
        return await asyncio.to_thread(self._upsert_skill_sync, skill)

    def _upsert_skill_sync(self, skill: SkillRecord) -> SkillRecord:
        with self._lock:
            conn = self._connect()
            conn.execute(
                """
                INSERT INTO skills (
                    id, slug, version, status, file_path, content_hash,
                    trigger_description, required_tools_json, parameters_json,
                    source_task_id, parent_version, verification_score,
                    metrics_json, embedding_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug, version) DO UPDATE SET
                    status = excluded.status,
                    file_path = excluded.file_path,
                    content_hash = excluded.content_hash,
                    trigger_description = excluded.trigger_description,
                    required_tools_json = excluded.required_tools_json,
                    parameters_json = excluded.parameters_json,
                    parent_version = excluded.parent_version,
                    verification_score = excluded.verification_score,
                    metrics_json = excluded.metrics_json,
                    embedding_json = excluded.embedding_json,
                    updated_at = excluded.updated_at
                """,
                (
                    str(skill.id),
                    skill.slug,
                    skill.version,
                    skill.status.value,
                    skill.file_path,
                    skill.content_hash,
                    skill.trigger_description,
                    json.dumps(skill.required_tools),
                    json.dumps(skill.parameters),
                    str(skill.source_task_id) if skill.source_task_id else None,
                    skill.parent_version,
                    skill.verification_score,
                    skill.metrics.model_dump_json(),
                    json.dumps(skill.embedding) if skill.embedding is not None else None,
                    skill.created_at.isoformat(),
                    skill.updated_at.isoformat(),
                ),
            )
            conn.commit()
        return skill

    async def get_skill(self, slug: str, version: str) -> SkillRecord | None:
        return await asyncio.to_thread(self._get_skill_sync, slug, version)

    def _get_skill_sync(self, slug: str, version: str) -> SkillRecord | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM skills WHERE slug = ? AND version = ?",
                (slug, version),
            ).fetchone()
        return _row_to_skill(row) if row is not None else None

    async def list_skills(
        self, *, slug: str | None = None, status: SkillStatus | None = None
    ) -> list[SkillRecord]:
        return await asyncio.to_thread(self._list_skills_sync, slug, status)

    def _list_skills_sync(
        self, slug: str | None, status: SkillStatus | None
    ) -> list[SkillRecord]:
        clauses: list[str] = []
        params: list[object] = []
        if slug is not None:
            clauses.append("slug = ?")
            params.append(slug)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                f"SELECT * FROM skills {where} ORDER BY slug ASC, updated_at DESC",
                tuple(params),
            ).fetchall()
        return [_row_to_skill(row) for row in rows]

    async def delete_skill(self, slug: str, version: str) -> bool:
        return await asyncio.to_thread(self._delete_skill_sync, slug, version)

    def _delete_skill_sync(self, slug: str, version: str) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM skills WHERE slug = ? AND version = ?", (slug, version)
            )
            conn.commit()
            return cur.rowcount > 0


def _row_to_task(row: sqlite3.Row) -> Task:
    return Task(
        id=UUID(row["id"]),
        user_id=row["user_id"],
        channel_id=row["channel_id"],
        channel_thread_id=row["channel_thread_id"],
        goal=row["goal"],
        success_criteria=json.loads(row["success_criteria_json"]),
        status=TaskStatus(row["status"]),
        dry_run=bool(row["dry_run"]),
        budget=TaskBudget.model_validate_json(row["budget_json"]),
        usage=BudgetUsage.model_validate_json(row["usage_json"]),
        plan=[PlanStep.model_validate(s) for s in json.loads(row["plan_json"])],
        parent_task_id=UUID(row["parent_task_id"]) if row["parent_task_id"] else None,
        error_reason=row["error_reason"],
        result_summary=row["result_summary"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_checkpoint(row: sqlite3.Row) -> TaskCheckpoint:
    return TaskCheckpoint(
        id=UUID(row["id"]),
        task_id=UUID(row["task_id"]),
        seq=int(row["seq"]),
        status=TaskStatus(row["status"]),
        plan=[PlanStep.model_validate(s) for s in json.loads(row["plan_json"])],
        messages=[Message.model_validate(m) for m in json.loads(row["messages_json"])],
        taint_state=[TaintTag.model_validate(t) for t in json.loads(row["taint_state_json"])],
        usage=BudgetUsage.model_validate_json(row["usage_json"]),
        idempotency_keys=json.loads(row["idempotency_keys_json"]),
        created_at=row["created_at"],
    )


def _row_to_trace(row: sqlite3.Row) -> TraceEvent:
    return TraceEvent(
        id=UUID(row["id"]),
        task_id=UUID(row["task_id"]),
        span_id=row["span_id"],
        parent_span_id=row["parent_span_id"],
        seq=int(row["seq"]),
        kind=TraceKind(row["kind"]),
        data=json.loads(row["data_json"]),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        cost_usd=float(row["cost_usd"]),
        latency_ms=float(row["latency_ms"]),
        created_at=row["created_at"],
    )


def _row_to_audit(row: sqlite3.Row) -> AuditEntry:
    return AuditEntry(
        seq=int(row["seq"]),
        id=UUID(row["id"]),
        task_id=UUID(row["task_id"]) if row["task_id"] else None,
        user_id=row["user_id"],
        event_type=row["event_type"],
        payload=json.loads(row["payload_json"]),
        prev_hash=row["prev_hash"],
        entry_hash=row["entry_hash"],
        created_at=row["created_at"],
    )


def _row_to_approval(row: sqlite3.Row) -> ApprovalRequest:
    return ApprovalRequest(
        id=UUID(row["id"]),
        task_id=UUID(row["task_id"]),
        policy_decision_id=UUID(row["policy_decision_id"]),
        user_id=row["user_id"],
        channel_id=row["channel_id"],
        tool_name=row["tool_name"],
        summary=row["summary"],
        args_preview=json.loads(row["args_preview_json"]),
        risk_tier=RiskTier(row["risk_tier"]),
        taint_context=[TaintTag.model_validate(t) for t in json.loads(row["taint_context_json"])],
        status=row["status"],
        scope=row["scope"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        expires_at=row["expires_at"],
    )


def _row_to_snapshot(row: sqlite3.Row) -> FileSnapshot:
    return FileSnapshot(
        id=UUID(row["id"]),
        task_id=UUID(row["task_id"]),
        step_seq=int(row["step_seq"]),
        path=row["path"],
        existed_before=bool(row["existed_before"]),
        backup_blob_path=row["backup_blob_path"],
        sha256_before=row["sha256_before"],
        sha256_after=row["sha256_after"],
        reverted=bool(row["reverted"]),
        created_at=row["created_at"],
    )


def _row_to_episodic(row: sqlite3.Row) -> EpisodicMemory:
    return EpisodicMemory(
        id=UUID(row["id"]),
        user_id=row["user_id"],
        task_id=UUID(row["task_id"]) if row["task_id"] else None,
        summary=row["summary"],
        key_events=json.loads(row["key_events_json"]),
        outcome=row["outcome"],
        embedding=json.loads(row["embedding_json"]) if row["embedding_json"] else None,
        importance=float(row["importance"]),
        consolidated_into=(
            UUID(row["consolidated_into"]) if row["consolidated_into"] else None
        ),
        access_count=int(row["access_count"]),
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
    )


def _row_to_semantic(row: sqlite3.Row) -> SemanticMemory:
    return SemanticMemory(
        id=UUID(row["id"]),
        user_id=row["user_id"],
        subject=row["subject"],
        predicate=row["predicate"],
        object_value=row["object_value"],
        confidence=float(row["confidence"]),
        provenance_task_id=(
            UUID(row["provenance_task_id"]) if row["provenance_task_id"] else None
        ),
        provenance_excerpt=row["provenance_excerpt"],
        embedding=json.loads(row["embedding_json"]) if row["embedding_json"] else None,
        status=row["status"],
        superseded_by=UUID(row["superseded_by"]) if row["superseded_by"] else None,
        valid_from=row["valid_from"],
        valid_until=row["valid_until"],
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
    )


def _row_to_skill(row: sqlite3.Row) -> SkillRecord:
    return SkillRecord(
        id=UUID(row["id"]),
        slug=row["slug"],
        version=row["version"],
        status=SkillStatus(row["status"]),
        file_path=row["file_path"],
        content_hash=row["content_hash"],
        trigger_description=row["trigger_description"],
        required_tools=json.loads(row["required_tools_json"]),
        parameters=json.loads(row["parameters_json"]),
        source_task_id=UUID(row["source_task_id"]) if row["source_task_id"] else None,
        parent_version=row["parent_version"],
        verification_score=(
            float(row["verification_score"]) if row["verification_score"] is not None else None
        ),
        metrics=SkillMetrics.model_validate_json(row["metrics_json"]),
        embedding=json.loads(row["embedding_json"]) if row["embedding_json"] else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
