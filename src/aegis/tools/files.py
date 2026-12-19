"""Workspace-scoped filesystem tools with strict canonical path containment."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aegis.core.errors import ToolError
from aegis.core.models import RiskTier, ToolResult
from aegis.tools.protocol import ToolContext, ToolSpec

_MAX_READ_BYTES = 200_000


def resolve_scoped_path(workspace_dir: Path, raw_path: str) -> Path:
    """Resolve `raw_path` inside `workspace_dir`, rejecting escapes and symlinks outside root."""
    if not raw_path or "\x00" in raw_path:
        raise ToolError("Invalid empty or null-containing path.")
    root = workspace_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)

    candidate = Path(raw_path)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()

    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ToolError(
            f"Path '{raw_path}' escapes the allowed workspace boundary ({root})."
        ) from exc
    return resolved


class ReadFileTool:
    """Read a UTF-8 text file within the task workspace."""

    spec = ToolSpec(
        name="read_file",
        description="Read a text file located inside the task workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace-relative file path."}
            },
            "required": ["path"],
        },
        risk_tier=RiskTier.AUTO_ALLOW,
        produces_untrusted_output=True,
    )

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel_path = str(arguments.get("path", ""))
        target = resolve_scoped_path(ctx.workspace_dir, rel_path)
        if not target.exists() or not target.is_file():
            raise ToolError(f"File not found: '{rel_path}'.")
        raw = target.read_bytes()
        truncated = len(raw) > _MAX_READ_BYTES
        text = raw[:_MAX_READ_BYTES].decode("utf-8", errors="replace")
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output=text,
            untrusted=True,
            metadata={"path": rel_path, "bytes": len(raw), "truncated": truncated},
        )


class WriteFileTool:
    """Write or overwrite a UTF-8 text file inside the task workspace."""

    spec = ToolSpec(
        name="write_file",
        description="Create or overwrite a text file inside the task workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace-relative file path."},
                "content": {"type": "string", "description": "Full UTF-8 file contents."},
            },
            "required": ["path", "content"],
        },
        risk_tier=RiskTier.ASK_ONCE_PER_SESSION,
    )

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel_path = str(arguments.get("path", ""))
        content = arguments.get("content")
        if not isinstance(content, str):
            raise ToolError("Argument 'content' must be a string.")
        target = resolve_scoped_path(ctx.workspace_dir, rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        target.write_text(content, encoding="utf-8")
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output=f"Wrote {len(content.encode('utf-8'))} bytes to {rel_path}.",
            metadata={"path": rel_path, "existed_before": existed},
        )


class ListFilesTool:
    """List files inside a workspace directory."""

    spec = ToolSpec(
        name="list_files",
        description="List files and folders inside the task workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Workspace-relative directory path (default '.').",
                }
            },
        },
        risk_tier=RiskTier.AUTO_ALLOW,
    )

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel_path = str(arguments.get("path") or ".")
        target = resolve_scoped_path(ctx.workspace_dir, rel_path)
        if not target.exists() or not target.is_dir():
            raise ToolError(f"Directory not found: '{rel_path}'.")
        root = ctx.workspace_dir.resolve()
        entries = sorted(
            str(p.relative_to(root)).replace("\\", "/") + ("/" if p.is_dir() else "")
            for p in target.iterdir()
        )
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output="\n".join(entries) if entries else "(empty directory)",
            metadata={"count": len(entries)},
        )


class DeleteFileTool:
    """Delete a file inside the task workspace."""

    spec = ToolSpec(
        name="delete_file",
        description="Delete a single file inside the task workspace.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace-relative file path."}
            },
            "required": ["path"],
        },
        risk_tier=RiskTier.ALWAYS_ASK,
    )

    async def execute(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel_path = str(arguments.get("path", ""))
        target = resolve_scoped_path(ctx.workspace_dir, rel_path)
        if not target.exists() or not target.is_file():
            raise ToolError(f"File not found: '{rel_path}'.")
        target.unlink()
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output=f"Deleted {rel_path}.",
            metadata={"path": rel_path},
        )
