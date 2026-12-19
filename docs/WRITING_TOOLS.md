# Writing NOMAD Tools

Every built-in, browser, and MCP tool implements the `Tool` protocol in `src/nomad/tools/protocol.py`:

```python
from nomad.core.models import RiskTier, ToolResult
from nomad.tools.protocol import ToolContext, ToolSpec

class HelloTool:
    spec = ToolSpec(
        name="hello",
        description="Return a friendly greeting.",
        parameters={
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
        risk_tier=RiskTier.AUTO_ALLOW,
        produces_untrusted_output=False,
    )

    async def execute(self, arguments: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult(
            tool_call_id="",
            tool_name=self.spec.name,
            ok=True,
            output=f"Hello, {arguments['name']}!",
        )
```

## Security Checklist
- Register the tool's risk tier inside `policies/default.yaml` (unregistered tools fall back to `default_tier: always_ask`).
- Set `produces_untrusted_output=True` for any tool reading external data (web, files, email, APIs, MCP) so output is wrapped in `<untrusted_data>` and scanned for prompt injection.
- Resolve all file paths with `resolve_scoped_path(ctx.workspace_dir, raw_path)`.
