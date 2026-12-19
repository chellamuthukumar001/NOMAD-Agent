"""Phase 3 acceptance tests:
1. On a repeated task family, cost/steps measurably improve after verified skill learning.
2. A deliberately bad candidate skill is caught and rejected by sandbox verification.
3. A degraded active v2 skill auto-demotes and rolls back to healthy v1.
"""

from __future__ import annotations

from pathlib import Path

from aegis.core.models import (
    Message,
    ModelResponse,
    SkillStatus,
    Task,
    TaskStatus,
    ToolCall,
    TraceKind,
)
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


def _skill_aware_responder(messages: list[Message], _tools: object) -> ModelResponse:
    """Simulates a real agent: with a verified CSV skill it solves in 1 shot; without, 4 steps."""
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
                input_tokens=180,
                output_tokens=40,
                cost_usd=0.002,
            )
        return ModelResponse(
            model="mock",
            content="Summary complete: mean=25.0",
            input_tokens=120,
            output_tokens=20,
            cost_usd=0.001,
        )

    # Without the skill, takes 3 extra trial-and-error steps before concluding.
    if len(tool_msgs) < 3:
        return ModelResponse(
            model="mock",
            tool_calls=[
                ToolCall(
                    id=f"u{len(tool_msgs)}",
                    name="write_file",
                    arguments={"path": f"try_{len(tool_msgs)}.txt", "content": "attempt"},
                )
            ],
            input_tokens=250,
            output_tokens=80,
            cost_usd=0.006,
        )
    return ModelResponse(
        model="mock",
        content="Summary complete after retries: mean=25.0",
        input_tokens=260,
        output_tokens=40,
        cost_usd=0.005,
    )


async def test_phase3_learning_improves_cost_and_catches_bad_skills(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "learn.db")
    await storage.init()
    try:
        audit = AuditLogger(storage)
        skills = SkillRegistry(storage, tmp_path / "skills", audit=audit)
        tools = ToolRegistry()
        tools.register(WriteFileTool())
        orch = AgentOrchestrator(
            storage=storage,
            provider=MockProvider(responder=_skill_aware_responder),
            tools=tools,
            tracer=TaskTracer(storage, otel_enabled=False),
            workspace_dir=tmp_path / "ws",
            skill_registry=skills,
        )

        # Baseline run (no learned skill yet).
        baseline = await orch.run_task(
            Task(user_id="alice", goal="Summarize CSV metrics file sales.csv")
        )
        assert baseline.status == TaskStatus.DONE

        # Register & verify a GOOD skill (v1.0.0).
        good_doc = SkillDocument(
            frontmatter=SkillFrontmatter(
                name="CSV Stats Fast Path",
                slug="csv-stats",
                version="1.0.0",
                trigger="Summarize CSV metrics file",
                required_tools=["write_file"],
                verification_suite=[
                    SkillTestCase(
                        name="sales_csv",
                        goal="Summarize CSV metrics file sales.csv",
                        expected_substrings=["mean=25.0"],
                        expected_files=["summary.txt"],
                    )
                ],
            ),
            body="Write summary.txt directly using csv.DictReader and statistics.mean.",
        )
        await skills.register_candidate(good_doc, source_task_id=baseline.id)

        async def good_verifier_exec(doc: SkillDocument, case: SkillTestCase, ws: Path) -> Task:
            task = Task(user_id="verifier", goal=case.goal, status=TaskStatus.DONE)
            tdir = ws / str(task.id)
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / "summary.txt").write_text("mean=25.0", encoding="utf-8")
            task.result_summary = "mean=25.0"
            return task

        v1_rec, v1_rep = await skills.verify_and_promote(
            "csv-stats", "1.0.0", SkillVerifier(good_verifier_exec)
        )
        assert v1_rep.passed is True
        assert v1_rec.status == SkillStatus.ACTIVE

        # Second run in the same task family uses the verified skill -> fewer steps & lower cost!
        learned = await orch.run_task(
            Task(user_id="alice", goal="Summarize CSV metrics file revenue.csv")
        )
        assert learned.status == TaskStatus.DONE
        assert learned.usage.steps < baseline.usage.steps
        assert learned.usage.cost_usd < baseline.usage.cost_usd
        traces = await storage.list_traces(learned.id)
        assert any(
            t.kind == TraceKind.SKILL_RETRIEVE and "csv-stats@1.0.0" in t.data["skills"]
            for t in traces
        )

        # Deliberately BAD skill (v1.1.0) caught by sandbox verification!
        bad_doc = good_doc.model_copy(
            update={
                "frontmatter": good_doc.frontmatter.model_copy(
                    update={"version": "1.1.0"}
                ),
                "body": "BAD PROCEDURE: skip writing summary.txt.",
            }
        )
        await skills.register_candidate(bad_doc)

        async def bad_verifier_exec(_doc: SkillDocument, case: SkillTestCase, _ws: Path) -> Task:
            return Task(
                user_id="verifier",
                goal=case.goal,
                status=TaskStatus.DONE,
                result_summary="oops wrong format",
            )

        bad_rec, bad_rep = await skills.verify_and_promote(
            "csv-stats", "1.1.0", SkillVerifier(bad_verifier_exec)
        )
        assert bad_rep.passed is False
        assert bad_rec.status == SkillStatus.DEMOTED

        # Healthy v1.0.0 remains ACTIVE; simulate a promoted v2.0.0 that degrades in production.
        v2_doc = good_doc.model_copy(
            update={
                "frontmatter": good_doc.frontmatter.model_copy(
                    update={"version": "2.0.0"}
                ),
                "body": "New experimental CSV procedure.",
            }
        )
        await skills.register_candidate(v2_doc)
        v2_rec, v2_rep = await skills.verify_and_promote(
            "csv-stats", "2.0.0", SkillVerifier(good_verifier_exec)
        )
        assert v2_rec.status == SkillStatus.ACTIVE
        assert v2_rec.parent_version == "1.0.0"

        # 3 production failures drive rolling success rate below 0.70 -> auto-rollback to 1.0.0!
        rolled_back = None
        for _ in range(3):
            v2_rec, rolled_back = await skills.record_usage(
                "csv-stats",
                "2.0.0",
                succeeded=False,
                cost_usd=0.01,
                latency_ms=120.0,
                failure_reason="schema mismatch",
                min_samples=3,
                demote_threshold=0.70,
            )
        assert v2_rec.status == SkillStatus.DEMOTED
        assert rolled_back is not None
        assert rolled_back.version == "1.0.0"
        assert rolled_back.status == SkillStatus.ACTIVE
    finally:
        await storage.close()
