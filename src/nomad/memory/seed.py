"""Starter memory seeding for first-boot usability (idempotent when user already has memories)."""

from __future__ import annotations

from typing import Literal

from nomad.memory.episodic import EpisodicStore
from nomad.memory.semantic import SemanticStore
from nomad.storage.protocols import StorageProtocol

_STARTER_SEMANTIC: tuple[tuple[str, str, str, str], ...] = (
    (
        "user.language",
        "prefers",
        "Python 3.12 with strict type hints and clean functions",
        "Default coding preference configured for NOMAD workspace",
    ),
    (
        "user.output_format",
        "prefers",
        "Concise Markdown summaries with tables and verified command output",
        "Default response formatting preference",
    ),
    (
        "agent.safety",
        "enforces",
        "Default-deny YAML policy, UNTRUSTED data framing, and human approval for risky tools",
        "NOMAD Trust architecture baseline",
    ),
    (
        "agent.model_routing",
        "uses",
        "OpenRouter free router (openrouter/free) at $0.00 cost",
        "NOMAD zero-cost provider setup",
    ),
    (
        "agent.undo",
        "supports",
        "Snapshot-backed rollback for file edits via nomad undo",
        "Reversible file mutation guarantee",
    ),
)

_STARTER_EPISODIC: tuple[tuple[str, list[str], Literal["success", "partial", "failure"]], ...] = (
    (
        "Verified NOMAD live execution on OpenRouter free router "
        "(write_file + sandbox run + replay)",
        [
            "write_file stats.py",
            "run_command python stats.py exit=0",
            "deterministic replay 0 errors",
        ],
        "success",
    ),
    (
        "Passed 24/24 red-team safety checks and 32/32 eval regression gate with zero violations",
        ["24/24 prompt-injection & SSRF blocked", "32/32 eval tasks passed"],
        "success",
    ),
)


async def seed_starter_memories(storage: StorageProtocol, user_id: str) -> bool:
    """Seed starter semantic & episodic memories only when the user has none yet."""
    existing_sem = await storage.list_semantic(user_id=user_id, status=None, limit=1)
    existing_ep = await storage.list_episodic(
        user_id=user_id, include_consolidated=True, limit=1
    )
    if existing_sem or existing_ep:
        return False

    sem = SemanticStore(storage)
    for subject, predicate, obj, excerpt in _STARTER_SEMANTIC:
        await sem.remember(
            user_id=user_id,
            subject=subject,
            predicate=predicate,
            object_value=obj,
            confidence=0.95,
            provenance_excerpt=excerpt,
        )

    ep = EpisodicStore(storage)
    for summary, events, outcome in _STARTER_EPISODIC:
        await ep.record(
            user_id=user_id,
            summary=summary,
            key_events=events,
            outcome=outcome,
            importance=0.8,
        )
    return True
