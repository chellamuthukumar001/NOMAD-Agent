"""SQLite WAL storage backend for zero-dependency local dev and Phase 1-3."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from uuid import UUID

from aegis.core.errors import StorageError
from aegis.core.models import (
    BudgetUsage,
    Message,
    PlanStep,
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
