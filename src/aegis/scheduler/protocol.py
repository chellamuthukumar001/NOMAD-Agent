"""Pluggable Trigger interface and ScheduleJob domain model."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from aegis.core.ids import new_id, utc_now


class ScheduleJob(BaseModel):
    """Configured recurring or event-driven trigger.

    `mode='suggest_only'` (default) ensures proactive triggers propose tasks for
    approval rather than acting silently outside granted permissions.
    """

    id: UUID = Field(default_factory=new_id)
    user_id: str
    name: str
    kind: Literal["cron", "webhook", "fs_watch", "email", "calendar"]
    spec: dict[str, Any] = Field(default_factory=dict)
    task_template: str
    mode: Literal["act_if_allowed", "suggest_only"] = "suggest_only"
    enabled: bool = True
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class TriggerEvent(BaseModel):
    """Normalized event emitted by cron, webhooks, FS watchers, or future email/calendar."""

    job_id: UUID
    user_id: str
    source: str
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utc_now)


class Trigger(Protocol):
    """Common interface for all scheduling and event trigger implementations."""

    @property
    def kind(self) -> str: ...

    async def poll(self, now: datetime) -> list[TriggerEvent]: ...
