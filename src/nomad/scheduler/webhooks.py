"""HMAC-SHA256 webhook signature verifier and event factory."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from nomad.scheduler.protocol import ScheduleJob, TriggerEvent


def verify_webhook_signature(secret: str, body: bytes, signature_header: str) -> bool:
    """Constant-time verification for `sha256=<hex>` webhook HMAC signatures."""
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=").strip().lower()
    return hmac.compare_digest(expected, provided)


def build_webhook_event(job: ScheduleJob, payload: dict[str, Any]) -> TriggerEvent:
    """Convert an authenticated webhook payload into a normalized TriggerEvent."""
    return TriggerEvent(
        job_id=job.id,
        user_id=job.user_id,
        source=f"webhook:{job.name}",
        payload=payload,
    )
