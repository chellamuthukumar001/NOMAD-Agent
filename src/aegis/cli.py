"""AEGIS Command-Line Interface."""

from __future__ import annotations

import asyncio
import shutil
from uuid import UUID

import typer
from rich.console import Console

from aegis.core.config import Settings
from aegis.core.models import Task, TaskBudget
from aegis.gateway.cli_channel import CLIChannel
from aegis.models.factory import build_provider
from aegis.observability.logging import configure_logging
from aegis.observability.replay import ReplayEngine
from aegis.observability.tracing import TaskTracer, configure_otel
from aegis.orchestrator.loop import AgentOrchestrator
from aegis.storage.sqlite import SQLiteStorage
from aegis.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from aegis.tools.registry import ToolRegistry
from aegis.tools.shell import RunCommandTool, build_sandbox_runner

app = typer.Typer(
    name="aegis",
    help="AEGIS — trustworthy, self-improving, observable autonomous AI agent.",
    no_args_is_help=True,
)
console = Console()


def build_default_registry(settings: Settings) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(ReadFileTool())
    registry.register(WriteFileTool())
    registry.register(ListFilesTool())
    registry.register(DeleteFileTool())
    runner = build_sandbox_runner(settings)
    registry.register(RunCommandTool(runner, timeout_s=settings.sandbox_timeout_s))
    return registry


def _build_runtime(settings: Settings) -> tuple[SQLiteStorage, AgentOrchestrator, CLIChannel]:
    settings.ensure_dirs()
    configure_logging(level=settings.log_level, json_logs=settings.log_json)
    if settings.otel_enabled:
        configure_otel(console_export=settings.otel_console_export)
    storage = SQLiteStorage(settings.db_path)
    provider = build_provider(settings)
    registry = build_default_registry(settings)
    tracer = TaskTracer(storage, otel_enabled=settings.otel_enabled)
    channel = CLIChannel(console)
    orchestrator = AgentOrchestrator(
        storage=storage,
        provider=provider,
        tools=registry,
        tracer=tracer,
        workspace_dir=settings.workspace_dir,
    )
    return storage, orchestrator, channel


@app.command()
def run(
    goal: str = typer.Argument(..., help="Goal for AEGIS to execute."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan without executing tools."),
    max_steps: int = typer.Option(None, "--max-steps", help="Override task step budget."),
    max_cost: float = typer.Option(None, "--max-cost", help="Override task USD budget."),
) -> None:
    """Run a task end-to-end and store its full trace."""
    settings = Settings()

    async def _go() -> None:
        storage, orchestrator, channel = _build_runtime(settings)
        await storage.init()
        try:
            budget = TaskBudget(
                max_steps=max_steps or settings.default_max_steps,
                max_tokens=settings.default_max_tokens,
                max_wall_clock_s=settings.default_max_wall_clock_s,
                max_cost_usd=max_cost if max_cost is not None else settings.default_max_cost_usd,
            )
            task = Task(
                user_id=settings.default_user_id,
                channel_id=channel.channel_id,
                goal=goal,
                dry_run=dry_run,
                budget=budget,
            )
            result = await orchestrator.run_task(task, on_event=channel.on_progress)
            channel.render_task_result(result)
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def status(limit: int = typer.Option(20, "--limit", help="Maximum tasks to show.")) -> None:
    """List recent tasks and their status/cost."""
    settings = Settings()

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            tasks = await storage.list_tasks(limit=limit)
            CLIChannel(console).render_tasks(tasks)
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def trace(task_id: str = typer.Argument(..., help="Task UUID to inspect.")) -> None:
    """Display the stored trace events for a task."""
    replay(task_id)


@app.command()
def replay(
    task_id: str = typer.Argument(..., help="Task UUID to replay deterministically."),
) -> None:
    """Replay a past task purely from stored TraceEvent records (zero API/tool calls)."""
    settings = Settings()
    uid = UUID(task_id)

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            report = await ReplayEngine(storage).replay(uid)
            CLIChannel(console).render_replay(report)
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def resume(task_id: str = typer.Argument(..., help="Interrupted task UUID to resume.")) -> None:
    """Resume an interrupted task from its latest checkpoint."""
    settings = Settings()
    uid = UUID(task_id)

    async def _go() -> None:
        storage, orchestrator, channel = _build_runtime(settings)
        await storage.init()
        try:
            result = await orchestrator.resume_task(uid, on_event=channel.on_progress)
            channel.render_task_result(result)
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def doctor() -> None:
    """Check local environment readiness (provider key, model, sandbox backend)."""
    settings = Settings()
    docker_ok = shutil.which("docker") is not None
    has_or_key = bool(
        settings.openrouter_api_key and settings.openrouter_api_key.get_secret_value()
    )
    console.print(f"[bold]Provider:[/bold] {settings.provider}")
    console.print(f"[bold]OpenRouter model:[/bold] {settings.openrouter_model}")
    console.print(f"[bold]OPENROUTER_API_KEY configured:[/bold] {has_or_key}")
    console.print(f"[bold]Sandbox backend:[/bold] {settings.sandbox_backend}")
    console.print(f"[bold]Docker available:[/bold] {docker_ok}")
    console.print(f"[bold]Database path:[/bold] {settings.db_path}")
    console.print(f"[bold]Workspace dir:[/bold] {settings.workspace_dir}")


if __name__ == "__main__":
    app()
