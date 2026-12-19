"""MCP (Model Context Protocol) client adapter wrapping external tools safely.

Every MCP tool registered into ToolRegistry passes through PolicyEngine before execution
and marks all output as UNTRUSTED data.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from nomad.core.errors import ToolError
from nomad.core.models import RiskTier, ToolResult
from nomad.tools.protocol import ToolContext, ToolSpec


@dataclass(frozen=True)
class MCPToolDefinition:
    """Descriptor returned by an MCP server's `tools/list` endpoint."""

    name: str
    description: str
    input_schema: dict[str, Any]


class MCPTransport(Protocol):
    """Minimal JSON-RPC transport protocol (stdio or HTTP/SSE) for MCP servers."""

    async def list_tools(self) -> list[MCPToolDefinition]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class MCPToolAdapter:
    """Adapts a single remote MCP tool into NOMAD's Tool protocol."""

    def __init__(
        self,
        *,
        server_name: str,
        definition: MCPToolDefinition,
        transport: MCPTransport,
        risk_tier: RiskTier = RiskTier.ALWAYS_ASK,
    ) -> None:
        self._server_name = server_name
        self._definition = definition
        self._transport = transport
        self._spec = ToolSpec(
            name=f"mcp_{server_name}_{definition.name}",
            description=f"[MCP:{server_name}] {definition.description}",
            parameters=definition.input_schema,
            risk_tier=risk_tier,
            produces_untrusted_output=True,
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    async def execute(self, arguments: dict[str, Any], _ctx: ToolContext) -> ToolResult:
        try:
            payload = await self._transport.call_tool(self._definition.name, arguments)
        except Exception as exc:
            raise ToolError(
                f"MCP tool '{self._spec.name}' failed: {type(exc).__name__}: {exc}",
                retryable=True,
            ) from exc

        is_error = bool(payload.get("isError", False))
        content = payload.get("content")
        if isinstance(content, list):
            text = "\n".join(
                str(block.get("text", block)) if isinstance(block, dict) else str(block)
                for block in content
            )
        elif isinstance(content, str):
            text = content
        else:
            text = json.dumps(payload, default=str)

        return ToolResult(
            tool_call_id="",
            tool_name=self._spec.name,
            ok=not is_error,
            output=text,
            error=(text[:300] if is_error else None),
            untrusted=True,
            metadata={"mcp_server": self._server_name, "mcp_tool": self._definition.name},
        )


async def load_mcp_tools(
    *,
    server_name: str,
    transport: MCPTransport,
    risk_tier: RiskTier = RiskTier.ALWAYS_ASK,
) -> list[MCPToolAdapter]:
    """Discover tools from an MCP server and wrap each with fail-safe defaults."""
    defs = await transport.list_tools()
    return [
        MCPToolAdapter(
            server_name=server_name,
            definition=d,
            transport=transport,
            risk_tier=risk_tier,
        )
        for d in defs
    ]
