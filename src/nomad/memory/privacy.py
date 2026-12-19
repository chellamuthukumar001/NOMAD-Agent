"""Per-user privacy commands: export-all and delete-all."""

from __future__ import annotations

from typing import Any

from nomad.policy.audit import AuditLogger
from nomad.storage.protocols import StorageProtocol


class MemoryPrivacyService:
    """Exports or permanently deletes all memories belonging to a single user."""

    def __init__(self, storage: StorageProtocol, audit: AuditLogger | None = None) -> None:
        self._storage = storage
        self._audit = audit

    async def export_all(self, user_id: str) -> dict[str, Any]:
        episodic = await self._storage.list_episodic(
            user_id=user_id, include_consolidated=True, limit=10_000
        )
        semantic = await self._storage.list_semantic(
            user_id=user_id, status=None, limit=10_000
        )
        return {
            "user_id": user_id,
            "episodic": [m.model_dump(mode="json") for m in episodic],
            "semantic": [m.model_dump(mode="json") for m in semantic],
        }

    async def delete_all(self, user_id: str) -> tuple[int, int]:
        ep_deleted, sem_deleted = await self._storage.purge_user_memories(user_id)
        if self._audit is not None:
            await self._audit.append(
                event_type="memory.purged",
                user_id=user_id,
                payload={"episodic_deleted": ep_deleted, "semantic_deleted": sem_deleted},
            )
        return ep_deleted, sem_deleted
