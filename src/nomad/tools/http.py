"""Network-allowlisted, SSRF-guarded HTTP fetch tool."""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from nomad.core.errors import ToolError
from nomad.core.models import RiskTier, ToolResult
from nomad.policy.engine import is_private_or_reserved_ip
from nomad.tools.protocol import ToolContext, ToolSpec

_MAX_RESPONSE_BYTES = 100_000


def _assert_host_resolves_public(host: str) -> None:
    if is_private_or_reserved_ip(host):
        raise ToolError(f"Blocked private/loopback/metadata host: {host}")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ToolError(f"DNS resolution failed for '{host}': {exc}") from exc
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ToolError(f"Host '{host}' resolves to blocked IP {addr}")


class HttpFetchTool:
    """GET a URL strictly allowed by PolicyEngine (output marked UNTRUSTED)."""

    spec = ToolSpec(
        name="http_fetch",
        description=(
            "Fetch text content from an HTTP/HTTPS URL permitted by the network allowlist. "
            "Response data is treated as UNTRUSTED."
        ),
        parameters={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Target http:// or https:// URL."}
            },
            "required": ["url"],
        },
        risk_tier=RiskTier.ALWAYS_ASK,
        produces_untrusted_output=True,
    )

    def __init__(
        self,
        *,
        block_private_ips: bool = True,
        timeout_s: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._block_private_ips = block_private_ips
        self._timeout_s = timeout_s
        self._external_client = client

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = str(arguments.get("url", "")).strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ToolError(f"Invalid HTTP URL: '{url}'.")
        if self._block_private_ips and self._external_client is None:
            _assert_host_resolves_public(parsed.hostname)
        elif self._block_private_ips and is_private_or_reserved_ip(parsed.hostname):
            raise ToolError(f"Blocked private/loopback/metadata host: {parsed.hostname}")

        if self._external_client is not None:
            return await self._do_get(self._external_client, url)
        async with httpx.AsyncClient(timeout=self._timeout_s, follow_redirects=False) as client:
            return await self._do_get(client, url)

    async def _do_get(self, client: httpx.AsyncClient, url: str) -> ToolResult:
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            raise ToolError(f"HTTP request failed: {exc}", retryable=True) from exc

        if 300 <= resp.status_code < 400:
            loc = resp.headers.get("location", "")
            raise ToolError(
                f"Redirect ({resp.status_code}) to '{loc}' was blocked; "
                "request the target URL directly so policy can re-check it."
            )

        raw = resp.content
        truncated = len(raw) > _MAX_RESPONSE_BYTES
        text = raw[:_MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=(200 <= resp.status_code < 300),
            output=text,
            error=(f"HTTP {resp.status_code}" if resp.status_code >= 400 else None),
            untrusted=True,
            metadata={"url": url, "status_code": resp.status_code, "truncated": truncated},
        )
