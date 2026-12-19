"""Browser automation tool with screenshot/vision support and SSRF-safe navigation."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from nomad.core.errors import ToolError
from nomad.core.models import RiskTier, ToolResult
from nomad.policy.engine import is_private_or_reserved_ip
from nomad.tools.protocol import ToolContext, ToolSpec


@dataclass(frozen=True)
class BrowserObservation:
    url: str
    title: str
    text: str
    screenshot_png: bytes | None = None


class BrowserBackend(Protocol):
    """Pluggable browser automation engine (e.g. Playwright/Chromium)."""

    async def navigate(self, url: str) -> BrowserObservation: ...
    async def click(self, selector: str) -> BrowserObservation: ...
    async def type_text(self, selector: str, text: str) -> BrowserObservation: ...
    async def screenshot(self) -> bytes: ...


class BrowserTool:
    """Safe browser tool marking all DOM text and screenshots as UNTRUSTED data."""

    spec = ToolSpec(
        name="browser_action",
        description=(
            "Interact with a web page (navigate, click, type, screenshot). "
            "All returned text and images are UNTRUSTED external content."
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["navigate", "click", "type", "screenshot"],
                },
                "url": {"type": "string"},
                "selector": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["action"],
        },
        risk_tier=RiskTier.ALWAYS_ASK,
        produces_untrusted_output=True,
    )

    def __init__(self, backend: BrowserBackend, *, block_private_ips: bool = True) -> None:
        self._backend = backend
        self._block_private_ips = block_private_ips

    async def execute(self, arguments: dict[str, Any], _ctx: ToolContext) -> ToolResult:
        action = str(arguments.get("action", "")).strip()
        if action == "navigate":
            url = str(arguments.get("url", "")).strip()
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ToolError(f"Unsupported browser URL: '{url}'.")
            if self._block_private_ips and is_private_or_reserved_ip(parsed.hostname):
                raise ToolError(f"Browser blocked private/metadata host: {parsed.hostname}")
            obs = await self._backend.navigate(url)
        elif action == "click":
            selector = str(arguments.get("selector", "")).strip()
            if not selector:
                raise ToolError("Argument 'selector' is required for click.")
            obs = await self._backend.click(selector)
        elif action == "type":
            selector = str(arguments.get("selector", "")).strip()
            text = str(arguments.get("text", ""))
            if not selector:
                raise ToolError("Argument 'selector' is required for type.")
            obs = await self._backend.type_text(selector, text)
        elif action == "screenshot":
            png = await self._backend.screenshot()
            b64 = base64.b64encode(png).decode("ascii")
            return ToolResult(
                tool_call_id="",
                tool_name=self.spec.name,
                ok=True,
                output=f"Captured screenshot ({len(png)} bytes).",
                untrusted=True,
                metadata={"screenshot_b64": b64, "bytes": len(png)},
            )
        else:
            raise ToolError(f"Unknown browser action: '{action}'.")

        meta: dict[str, Any] = {"url": obs.url, "title": obs.title}
        if obs.screenshot_png is not None:
            meta["screenshot_b64"] = base64.b64encode(obs.screenshot_png).decode("ascii")
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output=f"URL: {obs.url}\nTitle: {obs.title}\n\n{obs.text}",
            untrusted=True,
            metadata=meta,
        )
