"""Tool protocol, execution context, and JSON Schema specification."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from aegis.core.models import RiskTier, ToolResult


@dataclass(frozen=True)
class ToolContext:
    """Runtime execution context passed to every tool."""

    task_id: UUID
    user_id: str
    workspace_dir: Path
    step_seq: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSpec:
    """Declarative metadata used for model tool-calling schemas and policy checks."""

    name: str
    description: str
    parameters: dict[str, Any]
    risk_tier: RiskTier = RiskTier.AUTO_ALLOW
    retryable: bool = False
    produces_untrusted_output: bool = False

    def to_openai_schema(self) -> dict[str, Any]:
        """Serialize as an OpenAI-compatible function-calling tool definition."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class Tool(Protocol):
    """Protocol implemented by every AEGIS built-in and MCP tool."""

    @property
    def spec(self) -> ToolSpec: ...

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult: ...
