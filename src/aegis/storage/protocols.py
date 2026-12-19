"""Storage protocol shared across SQLite (Phase 1-3) and PostgreSQL (Phase 4)."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from aegis.core.models import Task, TaskCheckpoint, TaskStatus, TraceEvent


class StorageProtocol(Protocol):
    """Async repository interface for tasks, checkpoints, and trace events."""

    async def init(self) -> None:
        """Create schema / run migrations idempotently."""
        ...

    async def close(self) -> None:
        """Release underlying connections cleanly."""
        ...

    # --- Tasks ---
    async def create_task(self, task: Task) -> Task: ...
    async def get_task(self, task_id: UUID) -> Task | None: ...
    async def update_task(self, task: Task) -> Task: ...
    async def list_tasks(
        self,
        *,
        user_id: str | None = None,
        status: TaskStatus | None = None,
        limit: int = 50,
    ) -> list[Task]: ...

    # --- Checkpoints ---
    async def save_checkpoint(self, checkpoint: TaskCheckpoint) -> TaskCheckpoint: ...
    async def get_latest_checkpoint(self, task_id: UUID) -> TaskCheckpoint | None: ...
    async def list_checkpoints(self, task_id: UUID) -> list[TaskCheckpoint]: ...

    # --- Trace events ---
    async def append_trace(self, event: TraceEvent) -> TraceEvent: ...
    async def list_traces(self, task_id: UUID) -> list[TraceEvent]: ...
    async def next_trace_seq(self, task_id: UUID) -> int: ...
