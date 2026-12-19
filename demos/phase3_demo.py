"""Phase 3 (Learning) acceptance demo.

Demonstrates:
  1. Semantic memory with provenance & contradiction superseding (history preserved).
  2. Hybrid retrieval (vector + keyword + recency) within token budget.
  3. Verified skill learning measurably reducing steps and cost on a repeated task family.
  4. Deliberately bad skill rejected by sandbox verification.
  5. Degraded v2 skill auto-demoted and rolled back to healthy v1.

Usage:
  uv run python demos/phase3_demo.py
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from rich.console import Console
from rich.table import Table

from aegis.core.models import Message, ModelResponse, Task, TaskStatus, ToolCall
from aegis.memory.retrieval import MemoryRetriever
from aegis.memory.semantic import SemanticStore
from aegis.models.mock import MockProvider
from aegis.observability.tracing import TaskTracer
from aegis.orchestrator.loop import AgentOrchestrator
from aegis.policy.audit import AuditLogger
from aegis.skills.format import SkillDocument, SkillFrontmatter, SkillTestCase
from aegis.skills.registry import SkillRegistry
from aegis.skills.verifier import SkillVerifier
from aegis.storage.sqlite import SQLiteStorage
from aegis.tools.files import WriteFileTool
from aegis.tools.registry import ToolRegistry


def _responder(messages: list[Message], _tools: object) -> ModelResponse:
    has_skill = any("CSV Stats Fast Path" in m.content for m in messages if m.role == "system")
    tool_msgs = [m for m in messages if m.role == "tool"]
    if has_skill:
        if not tool_msgs:
            return ModelResponse(
                model="mock",
                tool_calls=[
                    ToolCall(
                        id="s1",
                        name="write_file",
                        arguments={"path": "summary.txt", "content": "mean=25.0"},
                    )
                ],
                input_tokens=160,
                output_tokens=35,
                cost_usd=0.002,
            )
        return ModelResponse(
            model="mock", content="mean=25.0", input_tokens=100, output_tokens=15, cost_usd=0.001
        )
    if len(tool_msgs) < 3:
        return ModelResponse(
            model="mock",
            tool_calls=[
                ToolCall(
                    id=f"u{len(tool_msgs)}",
                    name="write_file",
                    arguments={"path": f"try_{len(tool_msgs)}.txt", "content": "wip"},
                )
            ],
            input_tokens=240,
            output_tokens=70,
            cost_usd=0.006,
        )
    return ModelResponse(
        model="mock", content="mean=25.0", input_tokens=240, output_tokens=30, cost_usd=0.005
    )


async def run_demo() -> None:
    console = Console()
    demo_dir = Path(".aegis/phase3_demo")
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    demo_dir.mkdir(parents=True, exist_ok=True)

    storage = SQLiteStorage(demo_dir / "learn.db")
    await storage.init()
    try:
        # 1. Semantic contradiction superseding
        sem = SemanticStore(storage)
        await sem.remember(
            user_id="alice",
            subject="user.default_format",
            predicate="prefers",
            object_value="JSON",
            provenance_excerpt="Use JSON for reports",
        )
        _, superseded = await sem.remember(
            user_id="alice",
            subject="user.default_format",
            predicate="prefers",
            object_value="Markdown",
            provenance_excerpt="Switch default reports to Markdown",
        )
        console.print(
            f"[bold cyan]Memory contradiction resolved:[/bold cyan] "
            f"superseded '{superseded[0].object_value}' -> active 'Markdown'"
        )

        # 2. Skill learning benchmark
        audit = AuditLogger(storage)
        skills = SkillRegistry(storage, demo_dir / "skills", audit=audit)
        tools = ToolRegistry()
        tools.register(WriteFileTool())
        orch = AgentOrchestrator(
            storage=storage,
            provider=MockProvider(responder=_responder),
            tools=tools,
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=demo_dir / "ws",
            memory_retriever=MemoryRetriever(storage),
            skill_registry=skills,
        )

        baseline = await orch.run_task(
            Task(user_id="alice", goal="Summarize CSV metrics file sales.csv")
        )

        good_doc = SkillDocument(
            frontmatter=SkillFrontmatter(
                name="CSV Stats Fast Path",
                slug="csv-stats",
                version="1.0.0",
                trigger="Summarize CSV metrics file",
                required_tools=["write_file"],
                verification_suite=[
                    SkillTestCase(
                        name="sales",
                        goal="Summarize CSV metrics file sales.csv",
                        expected_substrings=["mean=25.0"],
                        expected_files=["summary.txt"],
                    )
                ],
            ),
            body="Write summary.txt directly with mean, min, and max.",
        )
        await skills.register_candidate(good_doc, source_task_id=baseline.id)

        async def pass_exec(_d: SkillDocument, case: SkillTestCase, ws: Path) -> Task:
            task = Task(user_id="verifier", goal=case.goal, status=TaskStatus.DONE)
            d = ws / str(task.id)
            d.mkdir(parents=True, exist_ok=True)
            (d / "summary.txt").write_text("mean=25.0", encoding="utf-8")
            task.result_summary = "mean=25.0"
            return task

        _, rep = await skills.verify_and_promote(
            "csv-stats", "1.0.0", SkillVerifier(pass_exec)
        )
        learned = await orch.run_task(
            Task(user_id="alice", goal="Summarize CSV metrics file revenue.csv")
        )

        table = Table(title="Skill Learning Benchmark (Same Task Family)")
        table.add_column("Run")
        table.add_column("Steps", justify="right")
        table.add_column("Tokens", justify="right")
        table.add_column("Cost", justify="right")
        table.add_row(
            "Before skill",
            str(baseline.usage.steps),
            str(baseline.usage.total_tokens),
            f"${baseline.usage.cost_usd:.4f}",
        )
        table.add_row(
            f"After csv-stats@1.0.0 (verify={rep.score:.2f})",
            str(learned.usage.steps),
            str(learned.usage.total_tokens),
            f"${learned.usage.cost_usd:.4f}",
        )
        console.print(table)

        # 3. Bad skill caught by verifier
        bad_doc = good_doc.model_copy(
            update={"frontmatter": good_doc.frontmatter.model_copy(update={"version": "1.1.0"})}
        )
        await skills.register_candidate(bad_doc)

        async def fail_exec(_d: SkillDocument, case: SkillTestCase, _ws: Path) -> Task:
            return Task(
                user_id="verifier", goal=case.goal, status=TaskStatus.DONE, result_summary="bad"
            )

        bad_rec, bad_rep = await skills.verify_and_promote(
            "csv-stats", "1.1.0", SkillVerifier(fail_exec)
        )
        console.print(
            f"[bold yellow]Bad skill rejected:[/bold yellow] "
            f"csv-stats@1.1.0 score={bad_rep.score:.2f} status={bad_rec.status.value}"
        )

        # 4. Degraded v2.0.0 auto-rolled back to healthy v1.0.0
        v2_doc = good_doc.model_copy(
            update={"frontmatter": good_doc.frontmatter.model_copy(update={"version": "2.0.0"})}
        )
        await skills.register_candidate(v2_doc)
        await skills.verify_and_promote("csv-stats", "2.0.0", SkillVerifier(pass_exec))
        rolled = None
        for _ in range(3):
            v2_rec, rolled = await skills.record_usage(
                "csv-stats",
                "2.0.0",
                succeeded=False,
                cost_usd=0.01,
                latency_ms=100.0,
                failure_reason="regression",
            )
        console.print(
            f"[bold green]Auto-rollback triggered:[/bold green] "
            f"v2.0.0={v2_rec.status.value} -> restored "
            f"v{rolled.version if rolled else '?'} ({rolled.status.value if rolled else '?'})"
        )
    finally:
        await storage.close()


if __name__ == "__main__":
    asyncio.run(run_demo())
