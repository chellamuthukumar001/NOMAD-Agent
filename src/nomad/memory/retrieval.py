"""Hybrid memory retrieval (vector + keyword + recency) within a strict token budget."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from nomad.core.ids import utc_now
from nomad.core.models import EpisodicMemory, SemanticMemory
from nomad.memory.embeddings import (
    Embedder,
    LocalHashEmbedder,
    approx_tokens,
    cosine_similarity,
    keyword_overlap,
)
from nomad.storage.protocols import StorageProtocol


@dataclass(frozen=True)
class RetrievalItem:
    kind: str  # "semantic" | "episodic"
    score: float
    text: str
    item_id: str


@dataclass
class RetrievalBundle:
    """Bounded context payload ready for injection into the agent prompt."""

    items: list[RetrievalItem] = field(default_factory=list)
    estimated_tokens: int = 0

    def render_prompt_block(self) -> str:
        if not self.items:
            return ""
        lines = ["Relevant memory (per-user provenance-backed context):"]
        for item in self.items:
            lines.append(f"- [{item.kind} score={item.score:.2f}] {item.text}")
        return "\n".join(lines)


def _recency_score(created_at: datetime, *, now: datetime, half_life_days: float) -> float:
    age_days = max(0.0, (now - created_at).total_seconds() / 86_400.0)
    return math.exp(-age_days / max(0.1, half_life_days))


class MemoryRetriever:
    """Ranks active semantic facts and episodic summaries with hybrid scoring."""

    def __init__(
        self,
        storage: StorageProtocol,
        embedder: Embedder | None = None,
        *,
        w_vec: float = 0.45,
        w_kw: float = 0.40,
        w_rec: float = 0.15,
        half_life_days: float = 30.0,
        min_relevance: float = 0.18,
        token_budget: int = 800,
    ) -> None:
        self._storage = storage
        self._embedder: Embedder = embedder or LocalHashEmbedder()
        self._w_vec = w_vec
        self._w_kw = w_kw
        self._w_rec = w_rec
        self._half_life_days = half_life_days
        self._min_relevance = min_relevance
        self._token_budget = token_budget

    async def retrieve(self, *, user_id: str, query: str) -> RetrievalBundle:
        q_emb = self._embedder.embed(query)
        now = utc_now()
        scored: list[RetrievalItem] = []

        semantics: list[SemanticMemory] = await self._storage.list_semantic(
            user_id=user_id, status="active", limit=500
        )
        for sem in semantics:
            doc = f"{sem.subject} {sem.predicate} {sem.object_value}"
            score = (
                self._w_vec * cosine_similarity(q_emb, sem.embedding)
                + self._w_kw * keyword_overlap(query, doc)
                + self._w_rec
                * _recency_score(sem.created_at, now=now, half_life_days=self._half_life_days)
            )
            if score >= self._min_relevance:
                scored.append(
                    RetrievalItem(
                        kind="semantic",
                        score=round(score, 4),
                        text=f"{sem.subject} {sem.predicate}: {sem.object_value}",
                        item_id=str(sem.id),
                    )
                )

        episodes: list[EpisodicMemory] = await self._storage.list_episodic(
            user_id=user_id, include_consolidated=False, limit=200
        )
        for ep in episodes:
            doc = f"{ep.summary} {' '.join(ep.key_events)}"
            score = (
                self._w_vec * cosine_similarity(q_emb, ep.embedding)
                + self._w_kw * keyword_overlap(query, doc)
                + self._w_rec
                * _recency_score(ep.created_at, now=now, half_life_days=self._half_life_days)
            ) * (0.5 + 0.5 * ep.importance)
            if score >= self._min_relevance:
                scored.append(
                    RetrievalItem(
                        kind="episodic",
                        score=round(score, 4),
                        text=f"({ep.outcome}) {ep.summary}",
                        item_id=str(ep.id),
                    )
                )

        scored.sort(key=lambda it: it.score, reverse=True)
        bundle = RetrievalBundle()
        for item in scored:
            cost = approx_tokens(item.text) + 8
            if bundle.estimated_tokens + cost > self._token_budget:
                break
            bundle.items.append(item)
            bundle.estimated_tokens += cost
        return bundle
