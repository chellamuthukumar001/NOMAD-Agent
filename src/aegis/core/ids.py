"""ID generation and UTC clock helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4


def new_id() -> UUID:
    """Generate a new random UUID."""
    return uuid4()


def new_span_id() -> str:
    """Generate a 16-hex-character span identifier."""
    return uuid4().hex[:16]


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)
