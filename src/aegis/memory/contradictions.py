"""Contradiction resolution for semantic memory (supersede with history)."""

from __future__ import annotations

from aegis.core.ids import utc_now
from aegis.core.models import SemanticMemory


def normalize_key(value: str) -> str:
    return " ".join(value.lower().strip().split())


def find_conflicts(
    *,
    existing_active: list[SemanticMemory],
    subject: str,
    predicate: str,
    new_value: str,
) -> list[SemanticMemory]:
    """Identify active facts with the same (subject, predicate) and a conflicting value."""
    sub_norm = normalize_key(subject)
    pred_norm = normalize_key(predicate)
    val_norm = normalize_key(new_value)

    conflicts: list[SemanticMemory] = []
    for mem in existing_active:
        if mem.status != "active":
            continue
        if (
            normalize_key(mem.subject) == sub_norm
            and normalize_key(mem.predicate) == pred_norm
            and normalize_key(mem.object_value) != val_norm
        ):
            conflicts.append(mem)
    return conflicts


def mark_superseded(old: SemanticMemory, replacement: SemanticMemory) -> SemanticMemory:
    """Transition an older conflicting fact to superseded while keeping history intact."""
    old.status = "superseded"
    old.superseded_by = replacement.id
    old.valid_until = utc_now()
    return old
