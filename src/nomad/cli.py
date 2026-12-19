"""NOMAD Command-Line Interface."""

from __future__ import annotations

import asyncio
import shutil
from uuid import UUID

import typer
from rich.console import Console

from nomad.core.config import Settings
from nomad.core.models import Task, TaskBudget
from nomad.gateway.cli_channel import CLIChannel
from nomad.memory.consolidation import MemoryConsolidator
from nomad.memory.privacy import MemoryPrivacyService
from nomad.memory.retrieval import MemoryRetriever
from nomad.memory.seed import seed_starter_memories
from nomad.memory.semantic import SemanticStore
from nomad.models.factory import build_provider
from nomad.observability.logging import configure_logging
from nomad.observability.replay import ReplayEngine
from nomad.observability.tracing import TaskTracer, configure_otel
from nomad.orchestrator.loop import AgentOrchestrator
from nomad.policy.approvals import ApprovalService
from nomad.policy.audit import AuditLogger
from nomad.policy.engine import PolicyEngine
from nomad.policy.loader import load_policy
from nomad.policy.snapshots import SnapshotManager
from nomad.skills.registry import SkillRegistry
from nomad.storage.sqlite import SQLiteStorage
from nomad.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from nomad.tools.http import HttpFetchTool
from nomad.tools.registry import ToolRegistry
from nomad.tools.shell import RunCommandTool, build_sandbox_runner

app = typer.Typer(
    name="nomad",
    help="NOMAD — trustworthy, self-improving, observable autonomous AI agent.",
    no_args_is_help=True,
)
audit_app = typer.Typer(help="Inspect and verify the append-only hash-chained audit log.")
memory_app = typer.Typer(help="Manage per-user episodic/semantic memory and privacy.")
skill_app = typer.Typer(help="Inspect verified procedural skills.")
app.add_typer(audit_app, name="audit")
app.add_typer(memory_app, name="memory")
app.add_typer(skill_app, name="skill")
console = Console()


def build_default_registry(settings: Settings) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(ReadFileTool())
    registry.register(WriteFileTool())
    registry.register(ListFilesTool())
    registry.register(DeleteFileTool())
    registry.register(HttpFetchTool())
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
    policy_cfg = load_policy(settings.policy_path)
    policy = PolicyEngine(policy_cfg)
    audit = AuditLogger(storage)
    approvals = ApprovalService(storage, audit, timeout_s=settings.approval_timeout_s)
    snapshots = SnapshotManager(storage, settings.snapshot_dir)
    memory_retriever = MemoryRetriever(storage)
    skill_registry = SkillRegistry(storage, settings.skills_dir, audit=audit)
    orchestrator = AgentOrchestrator(
        storage=storage,
        provider=provider,
        tools=registry,
        tracer=tracer,
        workspace_dir=settings.workspace_dir,
        policy=policy,
        audit=audit,
        approvals=approvals,
        snapshots=snapshots,
        approval_handler=channel.request_approval,
        memory_retriever=memory_retriever,
        skill_registry=skill_registry,
    )
    return storage, orchestrator, channel


@app.command()
def run(
    goal: str = typer.Argument(..., help="Goal for NOMAD to execute."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan without executing tools."),
    max_steps: int = typer.Option(None, "--max-steps", help="Override task step budget."),
    max_cost: float = typer.Option(None, "--max-cost", help="Override task USD budget."),
) -> None:
    """Run a task end-to-end and store its full trace."""
    settings = Settings()

    async def _go() -> None:
        storage, orchestrator, channel = _build_runtime(settings)
        await storage.init()
        await SkillRegistry(storage, settings.skills_dir).sync_from_disk(activate_bundled=True)
        await seed_starter_memories(storage, settings.default_user_id)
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
        await SkillRegistry(storage, settings.skills_dir).sync_from_disk(activate_bundled=True)
        await seed_starter_memories(storage, settings.default_user_id)
        try:
            result = await orchestrator.resume_task(uid, on_event=channel.on_progress)
            channel.render_task_result(result)
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def undo(
    task_id: str = typer.Argument(..., help="Task UUID whose file edits should be reverted."),
    force: bool = typer.Option(False, "--force", help="Revert even if files changed afterwards."),
) -> None:
    """Undo snapshot-backed file edits made by a task."""
    settings = Settings()
    uid = UUID(task_id)

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            snapshots = SnapshotManager(storage, settings.snapshot_dir)
            report = await snapshots.undo_task(
                uid, settings.workspace_dir / str(uid), force=force
            )
            await AuditLogger(storage).append(
                event_type="file.reverted",
                user_id=settings.default_user_id,
                task_id=uid,
                payload={
                    "restored": report.restored,
                    "deleted": report.deleted,
                    "skipped_conflicts": report.skipped_conflicts,
                },
            )
            console.print(f"[green]Restored:[/green] {report.restored or 'none'}")
            console.print(f"[yellow]Deleted created files:[/yellow] {report.deleted or 'none'}")
            if report.skipped_conflicts:
                console.print(f"[red]Skipped conflicts:[/red] {report.skipped_conflicts}")
        finally:
            await storage.close()

    asyncio.run(_go())


@audit_app.command("verify")
def audit_verify() -> None:
    """Verify SHA-256 hash-chain integrity across the immutable audit log."""
    settings = Settings()

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            report = await AuditLogger(storage).verify_integrity()
            if report.ok:
                console.print(
                    f"[bold green]AUDIT OK[/bold green]: {report.entries_checked} entries verified."
                )
            else:
                console.print(
                    f"[bold red]AUDIT TAMPERED[/bold red] at seq={report.broken_at_seq}: "
                    f"{report.reason}"
                )
                raise typer.Exit(code=1)
        finally:
            await storage.close()

    asyncio.run(_go())


@memory_app.command("list")
def memory_list(
    user_id: str = typer.Option(None, "--user", help="User ID (defaults to config)."),
) -> None:
    """List active semantic memories for a user."""
    settings = Settings()
    uid = user_id or settings.default_user_id

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            facts = await SemanticStore(storage).list(user_id=uid, status="active")
            for f in facts:
                console.print(f"[{f.id}] {f.subject} {f.predicate}: {f.object_value}")
            if not facts:
                console.print("[dim]No active semantic memories.[/dim]")
        finally:
            await storage.close()

    asyncio.run(_go())


@memory_app.command("export")
def memory_export(
    user_id: str = typer.Option(None, "--user", help="User ID (defaults to config)."),
) -> None:
    """Export all memories for a user as JSON."""
    import json

    settings = Settings()
    uid = user_id or settings.default_user_id

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            bundle = await MemoryPrivacyService(storage).export_all(uid)
            console.print_json(json.dumps(bundle))
        finally:
            await storage.close()

    asyncio.run(_go())


@memory_app.command("purge")
def memory_purge(
    user_id: str = typer.Option(None, "--user", help="User ID (defaults to config)."),
) -> None:
    """Permanently delete all episodic and semantic memories for a user."""
    settings = Settings()
    uid = user_id or settings.default_user_id

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            ep, sem = await MemoryPrivacyService(storage, AuditLogger(storage)).delete_all(uid)
            console.print(f"Purged {ep} episodic and {sem} semantic memories for user '{uid}'.")
        finally:
            await storage.close()

    asyncio.run(_go())


@memory_app.command("consolidate")
def memory_consolidate(
    user_id: str = typer.Option(None, "--user", help="User ID (defaults to config)."),
) -> None:
    """Run memory consolidation (summarize old episodes, merge dupes, decay unused)."""
    settings = Settings()
    uid = user_id or settings.default_user_id

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        try:
            report = await MemoryConsolidator(storage).run(user_id=uid)
            console.print(
                f"Consolidated={report.episodes_consolidated} "
                f"decayed={report.episodes_decayed} "
                f"merged_dupes={report.semantic_duplicates_merged}"
            )
        finally:
            await storage.close()

    asyncio.run(_go())


@skill_app.command("list")
def skill_list() -> None:
    """List registered skills with versions, statuses, and rolling success rates."""
    settings = Settings()

    async def _go() -> None:
        storage = SQLiteStorage(settings.db_path)
        await storage.init()
        await SkillRegistry(storage, settings.skills_dir).sync_from_disk(activate_bundled=True)
        try:
            skills = await SkillRegistry(storage, settings.skills_dir).list_all()
            for s in skills:
                console.print(
                    f"{s.slug}@{s.version} [{s.status.value}] "
                    f"rolling={s.metrics.rolling_success_rate:.2f} uses={s.metrics.total_uses}"
                )
            if not skills:
                console.print("[dim]No skills registered yet.[/dim]")
        finally:
            await storage.close()

    asyncio.run(_go())


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", help="Bind port."),
) -> None:
    """Start the NOMAD FastAPI control-plane server."""
    import uvicorn

    uvicorn.run("nomad.api.app:create_app", factory=True, host=host, port=port, reload=False)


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
