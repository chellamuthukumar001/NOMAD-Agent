"""In-memory + pluggable SchedulerManager coordinating cron, webhooks, and FS watchers."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from aegis.core.ids import utc_now
from aegis.scheduler.cron import cron_matches
from aegis.scheduler.protocol import ScheduleJob, TriggerEvent


class SchedulerManager:
    """Tracks scheduled jobs and fires due events (defaulting to suggest_only)."""

    def __init__(self) -> None:
        self._jobs: dict[UUID, ScheduleJob] = {}
        self._history: list[TriggerEvent] = []

    def add_job(self, job: ScheduleJob) -> ScheduleJob:
        self._jobs[job.id] = job
        return job

    def list_jobs(self) -> list[ScheduleJob]:
        return list(self._jobs.values())

    def get_job(self, job_id: UUID) -> ScheduleJob | None:
        return self._jobs.get(job_id)

    def remove_job(self, job_id: UUID) -> bool:
        return self._jobs.pop(job_id, None) is not None

    def toggle_job(self, job_id: UUID, enabled: bool) -> ScheduleJob | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        job.enabled = enabled
        return job

    def list_events(self, limit: int = 50) -> list[TriggerEvent]:
        return list(reversed(self._history[-limit:]))

    def record_event(self, event: TriggerEvent) -> None:
        self._history.append(event)
        job = self._jobs.get(event.job_id)
        if job is not None:
            job.last_run_at = event.occurred_at

    def tick(self, now: datetime | None = None) -> list[TriggerEvent]:
        """Evaluate enabled cron jobs for the given minute (idempotent per minute)."""
        ts = now or utc_now()
        emitted: list[TriggerEvent] = []
        for job in self._jobs.values():
            if not job.enabled or job.kind != "cron":
                continue
            expr = str(job.spec.get("cron", ""))
            if not expr or not cron_matches(expr, ts):
                continue
            if (
                job.last_run_at is not None
                and job.last_run_at.year == ts.year
                and job.last_run_at.month == ts.month
                and job.last_run_at.day == ts.day
                and job.last_run_at.hour == ts.hour
                and job.last_run_at.minute == ts.minute
            ):
                continue
            ev = TriggerEvent(
                job_id=job.id,
                user_id=job.user_id,
                source=f"cron:{job.name}",
                payload={"task_template": job.task_template, "mode": job.mode},
                occurred_at=ts,
            )
            self.record_event(ev)
            emitted.append(ev)
        return emitted
