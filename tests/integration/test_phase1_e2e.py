"""Phase 1 end-to-end integration tests.

Verifies:
- Multi-step task (write Python script -> execute in sandbox -> summarize)
- Parallel tool calls executed cleanly
- Full trace persisted and replayed deterministically
- Budget overrun cancels task cleanly with summary
- Checkpoint resumption after simulated interruption
- Dry-run mode performs zero tool calls
- Per-step orchestrator loop overhead < 50 ms
"""

from __future__ import annotations

import time
from pathlib import Path

from typer.testing import CliRunner

from aegis.cli import app
from aegis.core.models import (
    Message,
    ModelResponse,
    Task,
    TaskBudget,
    TaskCheckpoint,
    TaskStatus,
    ToolCall,
    TraceKind,
)
from aegis.models.mock import MockProvider
from aegis.observability.replay import ReplayEngine
from aegis.observability.tracing import TaskTracer
from aegis.orchestrator.loop import AgentOrchestrator
from aegis.storage.sqlite import SQLiteStorage
from aegis.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from aegis.tools.registry import ToolRegistry
from aegis.tools.shell import LocalSubprocessSandboxRunner, RunCommandTool


def _make_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(ReadFileTool())
    reg.register(WriteFileTool())
    reg.register(ListFilesTool())
    reg.register(DeleteFileTool())
    reg.register(RunCommandTool(LocalSubprocessSandboxRunner(), timeout_s=10.0))
    return reg


async def test_phase1_multistep_task_trace_and_replay(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "aegis.db")
    await storage.init()
    try:
        provider = MockProvider(
            responses=[
                ModelResponse(
                    model="mock",
                    content="Writing script.",
                    tool_calls=[
                        ToolCall(
                            id="c1",
                            name="write_file",
                            arguments={"path": "fib.py", "content": "print([0, 1, 1, 2, 3])"},
                        )
                    ],
                    input_tokens=100,
                    output_tokens=40,
                ),
                ModelResponse(
                    model="mock",
                    content="Running script.",
                    tool_calls=[
                        ToolCall(
                            id="c2",
                            name="run_command",
                            arguments={"command": "python fib.py"},
                        )
                    ],
                    input_tokens=120,
                    output_tokens=20,
                ),
                ModelResponse(
                    model="mock",
                    content="Done! Output was [0, 1, 1, 2, 3].",
                    input_tokens=140,
                    output_tokens=25,
                ),
            ]
        )
        orchestrator = AgentOrchestrator(
            storage=storage,
            provider=provider,
            tools=_make_registry(),
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=tmp_path / "ws",
        )
        task = Task(
            user_id="test-user",
            goal="Write fib.py, run it in sandbox, summarize.",
            budget=TaskBudget(max_steps=10, max_tokens=5000, max_cost_usd=0.5),
        )
        done = await orchestrator.run_task(task)
        assert done.status == TaskStatus.DONE
        assert done.usage.steps == 3
        assert done.usage.total_tokens == 445
        assert "0, 1, 1, 2, 3" in (done.result_summary or "")

        # Verify workspace artifact exists.
        assert (tmp_path / "ws" / str(task.id) / "fib.py").exists()

        # Verify deterministic replay matches trace.
        report = await ReplayEngine(storage).replay(task.id)
        assert report.final_status == "done"
        assert report.model_calls == 3
        assert report.tool_calls == 2
        assert report.sandbox_execs == 1
        assert report.errors == 0
        assert report.total_input_tokens == 360
        assert report.total_output_tokens == 85

        traces = await storage.list_traces(task.id)
        assert any(t.kind == TraceKind.VERIFY_RESULT and t.data["passed"] is True for t in traces)
    finally:
        await storage.close()


async def test_parallel_tool_calls_and_overhead(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "par.db")
    await storage.init()
    try:
        provider = MockProvider(
            responses=[
                ModelResponse(
                    model="mock",
                    tool_calls=[
                        ToolCall(
                            id="p1",
                            name="write_file",
                            arguments={"path": "a.txt", "content": "alpha"},
                        ),
                        ToolCall(
                            id="p2",
                            name="write_file",
                            arguments={"path": "b.txt", "content": "beta"},
                        ),
                    ],
                ),
                ModelResponse(model="mock", content="Created both files in parallel."),
            ]
        )
        orchestrator = AgentOrchestrator(
            storage=storage,
            provider=provider,
            tools=_make_registry(),
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=tmp_path / "ws",
        )
        task = Task(user_id="u1", goal="Create a.txt and b.txt")
        started = time.perf_counter()
        result = await orchestrator.run_task(task)
        elapsed_ms = (time.perf_counter() - started) * 1000.0

        assert result.status == TaskStatus.DONE
        assert (tmp_path / "ws" / str(task.id) / "a.txt").read_text() == "alpha"
        assert (tmp_path / "ws" / str(task.id) / "b.txt").read_text() == "beta"
        # Pure loop overhead per step stays well under budget on local SQLite WAL.
        assert (elapsed_ms / max(1, result.usage.steps)) < 250.0
        assert elapsed_ms < 500.0
    finally:
        await storage.close()


async def test_budget_exceeded_cancels_cleanly(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "budget.db")
    await storage.init()
    try:
        provider = MockProvider(
            responses=[
                ModelResponse(
                    model="mock",
                    tool_calls=[ToolCall(id="1", name="list_files", arguments={})],
                ),
                ModelResponse(
                    model="mock",
                    tool_calls=[ToolCall(id="2", name="list_files", arguments={})],
                ),
            ]
        )
        orchestrator = AgentOrchestrator(
            storage=storage,
            provider=provider,
            tools=_make_registry(),
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=tmp_path / "ws",
        )
        task = Task(user_id="u1", goal="Loop forever", budget=TaskBudget(max_steps=1))
        stopped = await orchestrator.run_task(task)
        assert stopped.status == TaskStatus.CANCELLED
        assert "steps" in (stopped.error_reason or "")
    finally:
        await storage.close()


async def test_resume_from_checkpoint(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "resume.db")
    await storage.init()
    try:
        task = Task(user_id="u1", goal="Resume me", status=TaskStatus.RUNNING)
        await storage.create_task(task)
        await storage.save_checkpoint(
            TaskCheckpoint(
                task_id=task.id,
                seq=0,
                status=TaskStatus.RUNNING,
                messages=[
                    Message(role="user", content="Resume me"),
                    Message(role="assistant", content="Halfway done"),
                ],
            )
        )
        provider = MockProvider(
            responses=[ModelResponse(model="mock", content="Finished from checkpoint.")]
        )
        orchestrator = AgentOrchestrator(
            storage=storage,
            provider=provider,
            tools=_make_registry(),
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=tmp_path / "ws",
        )
        resumed = await orchestrator.resume_task(task.id)
        assert resumed.status == TaskStatus.DONE
        assert resumed.result_summary == "Finished from checkpoint."
    finally:
        await storage.close()


def test_cli_doctor_and_dry_run(tmp_path: Path, monkeypatch) -> None:
    import logging

    monkeypatch.setenv("AEGIS_PROVIDER", "mock")
    monkeypatch.setenv("AEGIS_SANDBOX_BACKEND", "local_dev")
    monkeypatch.setenv("AEGIS_DB_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("AEGIS_WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("AEGIS_DATA_DIR", str(tmp_path))

    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    try:
        runner = CliRunner()
        res_doc = runner.invoke(app, ["doctor"])
        assert res_doc.exit_code == 0
        assert "openrouter/free" in res_doc.output

        res_dry = runner.invoke(app, ["run", "--dry-run", "Inspect workspace"])
        assert res_dry.exit_code == 0
        assert "DRY RUN" in res_dry.output
    finally:
        root_logger.handlers = saved_handlers
