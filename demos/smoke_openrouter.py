"""Live OpenRouter free-model smoke test.

Usage:
  1. Copy `.env.example` to `.env`
  2. Set `OPENROUTER_API_KEY` (get a free key at https://openrouter.ai/keys)
  3. Run: `uv run python demos/smoke_openrouter.py`
"""

from __future__ import annotations

import asyncio

from rich.console import Console

from nomad.core.config import Settings
from nomad.core.errors import ConfigError
from nomad.core.models import Message
from nomad.models.factory import build_provider


async def main() -> None:
    console = Console()
    settings = Settings()
    try:
        provider = build_provider(settings)
    except ConfigError as exc:
        console.print(f"[bold yellow]Setup needed:[/bold yellow] {exc}")
        return

    console.print(
        f"[cyan]Calling[/cyan] provider={provider.name} model={provider.default_model} ..."
    )
    resp = await provider.generate(
        [Message(role="user", content="Reply with exactly: NOMAD OPENROUTER OK")]
    )
    console.print(f"[bold green]Model responded:[/bold green] {resp.content}")
    console.print(
        f"resolved_model={resp.model} tokens={resp.input_tokens + resp.output_tokens} "
        f"cost=${resp.cost_usd:.6f} latency={resp.latency_ms:.1f}ms"
    )


if __name__ == "__main__":
    asyncio.run(main())
