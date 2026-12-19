"""Tool registry with schema export and normalized execution."""

from __future__ import annotations

import time
from typing import Any

from aegis.core.errors import ToolError
from aegis.core.models import ToolCall, ToolResult
from aegis.tools.protocol import Tool, ToolContext, ToolSpec


class ToolRegistry:
    """Central catalog of tools available to the orchestrator."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        name = tool.spec.name
        if name in self._tools:
            raise ValueError(f"Tool '{name}' is already registered.")
        self._tools[name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_specs(self, allowed: list[str] | None = None) -> list[ToolSpec]:
        if allowed is None:
            return [t.spec for t in self._tools.values()]
        allowed_set = set(allowed)
        return [t.spec for name, t in self._tools.items() if name in allowed_set]

    def openai_schemas(self, allowed: list[str] | None = None) -> list[dict[str, Any]]:
        return [spec.to_openai_schema() for spec in self.list_specs(allowed=allowed)]

    async def execute(
        self,
        call: ToolCall,
        ctx: ToolContext,
        *,
        allowed: list[str] | None = None,
    ) -> ToolResult:
        """Execute a registered tool call, capturing errors as structured ToolResult."""
        started = time.perf_counter()
        if allowed is not None and call.name not in allowed:
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                ok=False,
                output="",
                error=f"Tool '{call.name}' is not permitted in this step's scope.",
                latency_ms=0.0,
            )

        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                ok=False,
                output="",
                error=f"Unknown tool: '{call.name}'.",
                latency_ms=0.0,
            )

        try:
            result = await tool.execute(call.arguments, ctx)
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return result.model_copy(
                update={
                    "tool_call_id": call.id,
                    "tool_name": call.name,
                    "latency_ms": elapsed,
                    "untrusted": result.untrusted or tool.spec.produces_untrusted_output,
                }
            )
        except ToolError as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                ok=False,
                output="",
                error=str(exc),
                latency_ms=elapsed,
                metadata={"retryable": exc.retryable},
            )
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000.0, 2)
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                ok=False,
                output="",
                error=f"Unexpected tool failure ({type(exc).__name__}): {exc}",
                latency_ms=elapsed,
            )
