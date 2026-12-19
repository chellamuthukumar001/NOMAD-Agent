"""Semantic memory store with provenance, user CRUD, and contradiction superseding."""

from __future__ import annotations

from uuid import UUID

from nomad.core.ids import utc_now
from nomad.core.models import SemanticMemory
from nomad.memory.contradictions import find_conflicts, mark_superseded, normalize_key
from nomad.memory.embeddings import Embedder, LocalHashEmbedder
from nomad.storage.protocols import StorageProtocol


class SemanticStore:
    """Stores durable per-user facts with provenance and automatic superseding history."""

    def __init__(self, storage: StorageProtocol, embedder: Embedder | None = None) -> None:
        self._storage = storage
        self._embedder: Embedder = embedder or LocalHashEmbedder()

    async def remember(
        self,
        *,
        user_id: str,
        subject: str,
        predicate: str,
        object_value: str,
        confidence: float = 0.85,
        provenance_task_id: UUID | None = None,
        provenance_excerpt: str = "",
    ) -> tuple[SemanticMemory, list[SemanticMemory]]:
        """Persist a semantic fact, superseding conflicting active facts rather than stacking.

        Returns `(saved_memory, superseded_memories)`.
        """
        active = await self._storage.list_semantic(user_id=user_id, status="active", limit=500)
        conflicts = find_conflicts(
            existing_active=active,
            subject=subject,
            predicate=predicate,
            new_value=object_value,
        )

        # Deduplicate exact active (subject, predicate, object_value).
        sub_n = normalize_key(subject)
        pred_n = normalize_key(predicate)
        val_n = normalize_key(object_value)
        for mem in active:
            if (
                normalize_key(mem.subject) == sub_n
                and normalize_key(mem.predicate) == pred_n
                and normalize_key(mem.object_value) == val_n
            ):
                mem.confidence = max(mem.confidence, confidence)
                mem.last_accessed_at = utc_now()
                await self._storage.update_semantic(mem)
                return mem, []

        emb_text = f"{subject} {predicate} {object_value}"
        new_mem = SemanticMemory(
            user_id=user_id,
            subject=subject.strip(),
            predicate=predicate.strip(),
            object_value=object_value.strip(),
            confidence=max(0.0, min(1.0, confidence)),
            provenance_task_id=provenance_task_id,
            provenance_excerpt=provenance_excerpt,
            embedding=self._embedder.embed(emb_text),
            valid_from=utc_now(),
        )
        await self._storage.create_semantic(new_mem)

        superseded: list[SemanticMemory] = []
        for old in conflicts:
            mark_superseded(old, new_mem)
            await self._storage.update_semantic(old)
            superseded.append(old)

        return new_mem, superseded

    async def edit(
        self,
        user_id: str,
        mem_id: UUID,
        *,
        new_value: str,
        confidence: float | None = None,
    ) -> SemanticMemory | None:
        mem = await self._storage.get_semantic(user_id, mem_id)
        if mem is None:
            return None
        mem.object_value = new_value.strip()
        if confidence is not None:
            mem.confidence = max(0.0, min(1.0, confidence))
        mem.embedding = self._embedder.embed(f"{mem.subject} {mem.predicate} {mem.object_value}")
        return await self._storage.update_semantic(mem)

    async def list(
        self, *, user_id: str, status: str | None = "active", limit: int = 500
    ) -> list[SemanticMemory]:
        return await self._storage.list_semantic(user_id=user_id, status=status, limit=limit)

    async def delete(self, user_id: str, mem_id: UUID) -> bool:
        return await self._storage.delete_semantic(user_id, mem_id)
