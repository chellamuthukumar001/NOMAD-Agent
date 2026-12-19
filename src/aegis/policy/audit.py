"""Immutable, append-only SHA-256 hash-chained audit log."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from aegis.core.ids import utc_now
from aegis.core.models import AuditEntry
from aegis.observability.logging import redact_data
from aegis.storage.protocols import StorageProtocol

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class AuditIntegrityReport:
    """Result of verifying the hash chain across all audit log entries."""

    ok: bool
    entries_checked: int
    broken_at_seq: int | None = None
    reason: str | None = None


def compute_entry_hash(
    *,
    seq: int,
    prev_hash: str,
    task_id: UUID | None,
    user_id: str,
    event_type: str,
    payload: dict[str, Any],
    created_at: datetime,
) -> str:
    """Compute canonical SHA-256 digest linking this entry to `prev_hash`."""
    canonical = json.dumps(
        {
            "seq": seq,
            "prev_hash": prev_hash,
            "task_id": str(task_id) if task_id else None,
            "user_id": user_id,
            "event_type": event_type,
            "payload": payload,
            "created_at": created_at.isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditLogger:
    """Appends redacted, hash-chained AuditEntry records and verifies chain integrity."""

    def __init__(self, storage: StorageProtocol) -> None:
        self._storage = storage
        self._lock = asyncio.Lock()

    async def append(
        self,
        *,
        event_type: str,
        user_id: str,
        payload: dict[str, Any],
        task_id: UUID | None = None,
    ) -> AuditEntry:
        async with self._lock:
            last = await self._storage.get_last_audit()
            seq = (last.seq + 1) if last is not None else 0
            prev_hash = last.entry_hash if last is not None else GENESIS_HASH
            clean_payload = redact_data(payload)
            created_at = utc_now()
            entry_hash = compute_entry_hash(
                seq=seq,
                prev_hash=prev_hash,
                task_id=task_id,
                user_id=user_id,
                event_type=event_type,
                payload=clean_payload,
                created_at=created_at,
            )
            entry = AuditEntry(
                seq=seq,
                task_id=task_id,
                user_id=user_id,
                event_type=event_type,
                payload=clean_payload,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
                created_at=created_at,
            )
            return await self._storage.append_audit(entry)

    async def verify_integrity(self, *, limit: int = 100_000) -> AuditIntegrityReport:
        entries = await self._storage.list_audit(limit=limit)
        expected_prev = GENESIS_HASH
        for expected_seq, entry in enumerate(entries):
            if entry.seq != expected_seq:
                return AuditIntegrityReport(
                    ok=False,
                    entries_checked=expected_seq,
                    broken_at_seq=entry.seq,
                    reason=f"Sequence gap: expected {expected_seq}, got {entry.seq}",
                )
            if entry.prev_hash != expected_prev:
                return AuditIntegrityReport(
                    ok=False,
                    entries_checked=expected_seq,
                    broken_at_seq=entry.seq,
                    reason="prev_hash mismatch (chain broken)",
                )
            recomputed = compute_entry_hash(
                seq=entry.seq,
                prev_hash=entry.prev_hash,
                task_id=entry.task_id,
                user_id=entry.user_id,
                event_type=entry.event_type,
                payload=entry.payload,
                created_at=entry.created_at,
            )
            if entry.entry_hash != recomputed:
                return AuditIntegrityReport(
                    ok=False,
                    entries_checked=expected_seq,
                    broken_at_seq=entry.seq,
                    reason="entry_hash mismatch (payload tampered)",
                )
            expected_prev = entry.entry_hash
        return AuditIntegrityReport(ok=True, entries_checked=len(entries))
