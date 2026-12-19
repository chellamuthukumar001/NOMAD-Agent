"""Phase 1 acceptance demo.

Demonstrates:
  1. Multi-step task execution: write a Python script, test it in the sandbox, summarize results.
  2. Full persistent trace stored in SQLite.
  3. Deterministic zero-API replay of the recorded trace.

Usage:
  uv run python demos/phase1_demo.py          # offline deterministic demo (MockProvider)
  uv run python demos/phase1_demo.py --live   # live via OpenRouter free models
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
from pathlib import Path

from rich.console import Console

from aegis.core.config import Settings
from aegis.core.models import ModelResponse, Task, TaskBudget, ToolCall
from aegis.gateway.cli_channel import CLIChannel
from aegis.models.factory import build_provider
from aegis.models.mock import MockProvider
from aegis.observability.replay import ReplayEngine
from aegis.observability.tracing import TaskTracer
from aegis.orchestrator.loop import AgentOrchestrator
from aegis.storage.sqlite import SQLiteStorage
from aegis.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from aegis.tools.registry import ToolRegistry
from aegis.tools.shell import (
    DockerSandboxRunner,
    LocalSubprocessSandboxRunner,
    RunCommandTool,
    SandboxRunner,
)

DEMO_GOAL = (
    "Create a Python script 'stats.py' that computes mean, median, and min/max "
    "for [12, 18, 25, 31, 44], run it in the sandbox, and summarize the results."
)

SCRIPT_SOURCE = '''import statistics

values = [12, 18, 25, 31, 44]
print(f"count={len(values)}")
print(f"min={min(values)} max={max(values)}")
print(f"mean={statistics.mean(values):.2f}")
print(f"median={statistics.median(values):.2f}")
'''


def _build_mock_provider() -> MockProvider:
    return MockProvider(
        responses=[
            ModelResponse(
                model="mock",
                content="I will create stats.py inside the workspace.",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="write_file",
                        arguments={"path": "stats.py", "content": SCRIPT_SOURCE},
                    )
                ],
                input_tokens=140,
                output_tokens=65,
                cost_usd=0.0,
                latency_ms=12.0,
            ),
            ModelResponse(
                model="mock",
                content="Now I will run stats.py in the sandbox to verify its output.",
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="run_command",
                        arguments={"command": "python stats.py"},
                    )
                ],
                input_tokens=190,
                output_tokens=30,
                cost_usd=0.0,
                latency_ms=9.5,
            ),
            ModelResponse(
                model="mock",
                content=(
                    "Created `stats.py` and executed it in the sandbox (exit_code=0).\n"
                    "Results for [12, 18, 25, 31, 44]: count=5, min=12, max=44, "
                    "mean=26.00, median=25.00."
                ),
                input_tokens=230,
                output_tokens=48,
                cost_usd=0.0,
                latency_ms=11.0,
            ),
        ]
    )


async def run_demo(*, live: bool) -> None:
    console = Console()
    demo_dir = Path(".aegis/phase1_demo")
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    demo_dir.mkdir(parents=True, exist_ok=True)

    db_path = demo_dir / "demo.db"
    workspace = demo_dir / "workspace"

    storage = SQLiteStorage(db_path)
    await storage.init()

    try:
        if live:
            settings = Settings()
            provider = build_provider(settings)
            console.print(
                f"[bold green]LIVE MODE[/bold green] using "
                f"{provider.name} / {provider.default_model}"
            )
        else:
            provider = _build_mock_provider()
            console.print(
                "[bold cyan]OFFLINE DEMO MODE[/bold cyan] using deterministic MockProvider"
            )

        runner: SandboxRunner
        if shutil.which("docker") is not None:
            runner = DockerSandboxRunner()
        else:
            runner = LocalSubprocessSandboxRunner()

        registry = ToolRegistry()
        registry.register(ReadFileTool())
        registry.register(WriteFileTool())
        registry.register(ListFilesTool())
        registry.register(DeleteFileTool())
        registry.register(RunCommandTool(runner, timeout_s=15.0))

        tracer = TaskTracer(storage, otel_enabled=True)
        channel = CLIChannel(console)
        orchestrator = AgentOrchestrator(
            storage=storage,
            provider=provider,
            tools=registry,
            tracer=tracer,
            workspace_dir=workspace,
        )

        task = Task(
            user_id="demo-user",
            channel_id="cli",
            goal=DEMO_GOAL,
            budget=TaskBudget(max_steps=10, max_tokens=40_000, max_cost_usd=0.50),
        )
        result = await orchestrator.run_task(task, on_event=channel.on_progress)
        channel.render_task_result(result)

        report = await ReplayEngine(storage).replay(result.id)
        channel.render_replay(report)
    finally:
        await storage.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="AEGIS Phase 1 Acceptance Demo")
    parser.add_argument("--live", action="store_true", help="Run against OpenRouter free models")
    args = parser.parse_args()
    asyncio.run(run_demo(live=args.live))


if __name__ == "__main__":
    main()
