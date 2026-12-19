"""Common Channel protocol so CLI, Telegram, Slack, and WhatsApp share one contract."""

from __future__ import annotations

from typing import Any, Protocol


class Channel(Protocol):
    """Outbound messaging interface implemented by every chat/CLI channel."""

    @property
    def channel_id(self) -> str: ...

    async def send_message(self, text: str) -> None: ...

    async def on_progress(self, event: str, payload: dict[str, Any]) -> None: ...
