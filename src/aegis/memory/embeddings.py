"""Deterministic local embedding protocol + cosine similarity helper.

Uses hashed word + character-trigram feature vectors offline with zero ML dependencies;
Phase 4 can swap in OpenRouter/OpenAI/Ollama embeddings via the same `Embedder` protocol.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class Embedder(Protocol):
    @property
    def dim(self) -> int: ...

    def embed(self, text: str) -> list[float]: ...


class LocalHashEmbedder:
    """Fast, deterministic L2-normalized feature-hashing embedder."""

    def __init__(self, dim: int = 128) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        for tok in tokens:
            _accumulate(vec, f"w:{tok}", 1.5, self._dim)
            if len(tok) >= 3:
                for i in range(len(tok) - 2):
                    _accumulate(vec, f"c:{tok[i : i + 3]}", 0.5, self._dim)

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            return [round(v / norm, 6) for v in vec]
        return vec


def _accumulate(vec: list[float], feature: str, weight: float, dim: int) -> None:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    idx = int.from_bytes(digest[:4], "little") % dim
    sign = 1.0 if (digest[4] & 1) == 0 else -1.0
    vec[idx] += sign * weight


def cosine_similarity(a: list[float] | None, b: list[float] | None) -> float:
    """Return cosine similarity in [0, 1] (clamped for retrieval ranking)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def keyword_overlap(query: str, document: str) -> float:
    """Return fraction of unique query tokens appearing in `document`."""
    q_tokens = set(_TOKEN_RE.findall(query.lower()))
    if not q_tokens:
        return 0.0
    d_tokens = set(_TOKEN_RE.findall(document.lower()))
    return len(q_tokens & d_tokens) / len(q_tokens)


def approx_tokens(text: str) -> int:
    """Cheap token estimate (~4 chars per token)."""
    return max(1, (len(text) + 3) // 4)
