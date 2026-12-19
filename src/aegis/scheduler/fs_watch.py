"""Polling filesystem watcher trigger emitting events on new/modified matching files."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from aegis.scheduler.protocol import ScheduleJob, TriggerEvent


class FileWatchTrigger:
    """Detects newly created or modified files matching a glob inside a directory."""

    def __init__(self, job: ScheduleJob) -> None:
        self._job = job
        self._root = Path(str(job.spec.get("path", ".")))
        self._pattern = str(job.spec.get("glob", "*"))
        self._seen: dict[str, float] = {}

    @property
    def kind(self) -> str:
        return "fs_watch"

    async def poll(self, now: datetime) -> list[TriggerEvent]:
        if not self._root.exists():
            return []
        events: list[TriggerEvent] = []
        for entry in sorted(self._root.glob(self._pattern)):
            if not entry.is_file():
                continue
            key = str(entry.resolve())
            mtime = entry.stat().st_mtime
            prev = self._seen.get(key)
            if prev is None or mtime > prev:
                self._seen[key] = mtime
                events.append(
                    TriggerEvent(
                        job_id=self._job.id,
                        user_id=self._job.user_id,
                        source=f"fs_watch:{self._job.name}",
                        payload={
                            "path": str(entry),
                            "event": "created" if prev is None else "modified",
                        },
                        occurred_at=now,
                    )
                )
        return events
