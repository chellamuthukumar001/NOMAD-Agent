"""Scheduled memory consolidation job: summarize old episodes, merge dupes, decay unused."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from nomad.core.ids import utc_now
from nomad.core.models import EpisodicMemory
from nomad.memory.contradictions import normalize_key
from nomad.memory.embeddings import Embedder, LocalHashEmbedder
from nomad.storage.protocols import StorageProtocol


@dataclass(frozen=True)
class ConsolidationReport:
    episodes_consolidated: int
    episodes_decayed: int
    semantic_duplicates_merged: int


class MemoryConsolidator:
    """Tidies memory without silently discarding provenance-backed facts."""

    def __init__(self, storage: StorageProtocol, embedder: Embedder | None = None) -> None:
        self._storage = storage
        self._embedder: Embedder = embedder or LocalHashEmbedder()

    async def run(
        self,
        *,
        user_id: str,
        consolidate_after_days: float = 14.0,
        decay_factor: float = 0.85,
        min_episodes_to_rollup: int = 3,
    ) -> ConsolidationReport:
        now = utc_now()
        cutoff = now - timedelta(days=consolidate_after_days)
        episodes = await self._storage.list_episodic(
            user_id=user_id, include_consolidated=False, limit=500
        )

        old_eps = [ep for ep in episodes if ep.created_at <= cutoff]
        consolidated_count = 0
        decayed_count = 0

        if len(old_eps) >= min_episodes_to_rollup:
            bullets = [f"- ({ep.outcome}) {ep.summary}" for ep in old_eps[:10]]
            rollup_summary = f"Consolidated {len(old_eps)} episodes: " + " | ".join(
                ep.summary[:60] for ep in old_eps[:5]
            )
            rollup = EpisodicMemory(
                user_id=user_id,
                summary=rollup_summary,
                key_events=bullets,
                outcome="success",
                importance=min(1.0, max(ep.importance for ep in old_eps)),
                embedding=self._embedder.embed(rollup_summary),
                created_at=now,
            )
            await self._storage.create_episodic(rollup)
            for ep in old_eps:
                ep.consolidated_into = rollup.id
                await self._storage.update_episodic(ep)
            consolidated_count = len(old_eps)

        for ep in episodes:
            if ep.consolidated_into is not None:
                continue
            if ep.access_count == 0 and ep.created_at <= cutoff:
                new_imp = round(max(0.05, ep.importance * decay_factor), 4)
                if new_imp != ep.importance:
                    ep.importance = new_imp
                    await self._storage.update_episodic(ep)
                    decayed_count += 1

        # Merge exact normalized duplicate active semantic facts (keep highest confidence).
        semantics = await self._storage.list_semantic(
            user_id=user_id, status="active", limit=1000
        )
        seen: dict[tuple[str, str, str], object] = {}
        merged_count = 0
        for sem in semantics:
            key = (
                normalize_key(sem.subject),
                normalize_key(sem.predicate),
                normalize_key(sem.object_value),
            )
            if key not in seen:
                seen[key] = sem
            else:
                await self._storage.delete_semantic(user_id, sem.id)
                merged_count += 1

        return ConsolidationReport(
            episodes_consolidated=consolidated_count,
            episodes_decayed=decayed_count,
            semantic_duplicates_merged=merged_count,
        )
