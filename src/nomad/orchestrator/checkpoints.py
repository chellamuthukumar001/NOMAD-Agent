"""Checkpoint persistence for crash recovery and idempotent task resumption."""

from __future__ import annotations

from uuid import UUID

from nomad.core.models import (
    BudgetUsage,
    Message,
    PlanStep,
    TaintTag,
    TaskCheckpoint,
    TaskStatus,
)
from nomad.storage.protocols import StorageProtocol


class CheckpointManager:
    """Saves monotonic TaskCheckpoint records and restores latest state on resume."""

    def __init__(self, storage: StorageProtocol) -> None:
        self._storage = storage

    async def save(
        self,
        *,
        task_id: UUID,
        seq: int,
        status: TaskStatus,
        plan: list[PlanStep],
        messages: list[Message],
        taint_state: list[TaintTag],
        usage: BudgetUsage,
        idempotency_keys: list[str],
    ) -> TaskCheckpoint:
        checkpoint = TaskCheckpoint(
            task_id=task_id,
            seq=seq,
            status=status,
            plan=list(plan),
            messages=list(messages),
            taint_state=list(taint_state),
            usage=usage.model_copy(),
            idempotency_keys=list(idempotency_keys),
        )
        return await self._storage.save_checkpoint(checkpoint)

    async def latest(self, task_id: UUID) -> TaskCheckpoint | None:
        return await self._storage.get_latest_checkpoint(task_id)
