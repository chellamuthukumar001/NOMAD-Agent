"""Episodic memory store recording past task outcomes and key events."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from aegis.core.ids import utc_now
from aegis.core.models import EpisodicMemory
from aegis.memory.embeddings import Embedder, LocalHashEmbedder
from aegis.storage.protocols import StorageProtocol


class EpisodicStore:
    """Per-user CRUD store for episodic task memories."""

    def __init__(self, storage: StorageProtocol, embedder: Embedder | None = None) -> None:
        self._storage = storage
        self._embedder: Embedder = embedder or LocalHashEmbedder()

    async def record(
        self,
        *,
        user_id: str,
        summary: str,
        key_events: list[str] | None = None,
        outcome: Literal["success", "partial", "failure"] = "success",
        task_id: UUID | None = None,
        importance: float = 0.5,
    ) -> EpisodicMemory:
        text_for_emb = f"{summary} {' '.join(key_events or [])}"
        mem = EpisodicMemory(
            user_id=user_id,
            task_id=task_id,
            summary=summary,
            key_events=list(key_events or []),
            outcome=outcome,
            importance=max(0.0, min(1.0, importance)),
            embedding=self._embedder.embed(text_for_emb),
            created_at=utc_now(),
        )
        return await self._storage.create_episodic(mem)

    async def list(
        self, *, user_id: str, include_consolidated: bool = False, limit: int = 200
    ) -> list[EpisodicMemory]:
        return await self._storage.list_episodic(
            user_id=user_id, include_consolidated=include_consolidated, limit=limit
        )

    async def delete(self, user_id: str, mem_id: UUID) -> bool:
        return await self._storage.delete_episodic(user_id, mem_id)

    async def mark_accessed(self, mem: EpisodicMemory) -> None:
        mem.access_count += 1
        mem.last_accessed_at = utc_now()
        await self._storage.update_episodic(mem)
