"""Unit tests for skill Markdown+YAML format, proposer, verifier, and rollback."""

from __future__ import annotations

from pathlib import Path

from nomad.core.models import SkillStatus, Task, TaskStatus, TraceEvent, TraceKind
from nomad.policy.audit import AuditLogger
from nomad.skills.format import (
    SkillDocument,
    SkillFrontmatter,
    SkillTestCase,
    parse_skill_markdown,
)
from nomad.skills.proposer import SkillProposer
from nomad.skills.registry import SkillRegistry
from nomad.skills.verifier import SkillVerifier
from nomad.storage.sqlite import SQLiteStorage


def test_skill_markdown_yaml_roundtrip() -> None:
    doc = SkillDocument(
        frontmatter=SkillFrontmatter(
            name="CSV Summary",
            slug="csv-summary",
            version="1.0.0",
            trigger="Summarize a CSV file",
            required_tools=["read_file", "run_command"],
            known_pitfalls=["Handle UTF-8 BOM"],
            verification_suite=[
                SkillTestCase(
                    name="basic",
                    goal="Summarize data.csv",
                    expected_substrings=["mean="],
                )
            ],
        ),
        body="# CSV Summary\n\n## Procedure\n1. Read CSV.\n2. Compute stats.",
    )
    rendered = doc.render_markdown()
    parsed = parse_skill_markdown(rendered)
    assert parsed.frontmatter.slug == "csv-summary"
    assert parsed.frontmatter.version == "1.0.0"
    assert parsed.frontmatter.verification_suite[0].expected_substrings == ["mean="]
    assert doc.content_hash() == parsed.content_hash()


def test_skill_proposer_extracts_successful_steps() -> None:
    task = Task(user_id="u1", goal="Generate fibonacci script")
    traces = [
        TraceEvent(
            task_id=task.id,
            span_id="s1",
            seq=0,
            kind=TraceKind.TOOL_CALL,
            data={"tool_name": "write_file", "arguments": {"path": "fib.py"}, "ok": True},
        ),
        TraceEvent(
            task_id=task.id,
            span_id="s2",
            seq=1,
            kind=TraceKind.TOOL_CALL,
            data={
                "tool_name": "run_command",
                "arguments": {"command": "python fib.py"},
                "ok": False,
            },
        ),
    ]
    proposed = SkillProposer().propose_from_trace(task=task, traces=traces)
    assert "write_file" in proposed.frontmatter.required_tools
    assert "run_command" not in proposed.frontmatter.required_tools
    assert proposed.frontmatter.known_pitfalls  # captured from failed step


async def test_candidate_skill_not_matched_until_verified(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "skills.db")
    await storage.init()
    try:
        reg = SkillRegistry(storage, tmp_path / "skills", audit=AuditLogger(storage))
        doc = SkillDocument(
            frontmatter=SkillFrontmatter(
                name="CSV Report",
                slug="csv-report",
                version="1.0.0",
                trigger="Summarize numeric columns from a CSV file",
                verification_suite=[
                    SkillTestCase(
                        name="smoke",
                        goal="Summarize data.csv",
                        expected_substrings=["mean="],
                    )
                ],
            ),
            body="Use statistics.mean on CSV rows.",
        )
        rec = await reg.register_candidate(doc)
        assert rec.status == SkillStatus.CANDIDATE
        # Candidate must NOT be returned for prompt injection!
        assert await reg.match_active_skills("Summarize CSV numeric columns") == []

        async def passing_exec(_d: SkillDocument, case: SkillTestCase, _ws: Path) -> Task:
            return Task(
                user_id="verifier",
                goal=case.goal,
                status=TaskStatus.DONE,
                result_summary="mean=20.0",
            )

        promoted, report = await reg.verify_and_promote(
            "csv-report", "1.0.0", SkillVerifier(passing_exec)
        )
        assert report.passed is True
        assert promoted.status == SkillStatus.ACTIVE

        matched = await reg.match_active_skills("Summarize CSV numeric columns")
        assert len(matched) == 1
        assert matched[0].record.version == "1.0.0"
    finally:
        await storage.close()


async def test_sync_from_disk_loads_bundled_skills_and_flags_manual_edits(tmp_path: Path) -> None:
    storage = SQLiteStorage(tmp_path / "sync.db")
    await storage.init()
    try:
        reg = SkillRegistry(storage, Path("skills"))
        count = await reg.sync_from_disk(activate_bundled=True)
        assert count >= 5
        active = await storage.list_skills(status=SkillStatus.ACTIVE)
        slugs = {s.slug for s in active}
        assert {"python-script-runner", "csv-summary-report", "workspace-audit"} <= slugs

        # Second sync with unchanged files is a no-op.
        assert await reg.sync_from_disk(activate_bundled=True) == 0

        # Editing a SKILL.md on disk resets that version to CANDIDATE for re-verification.
        local_skills = tmp_path / "local_skills"
        local_reg = SkillRegistry(storage, local_skills)
        sample_dir = local_skills / "custom-skill" / "v1.0.0"
        sample_dir.mkdir(parents=True)
        md_file = sample_dir / "SKILL.md"
        md_file.write_text(
            SkillDocument(
                frontmatter=SkillFrontmatter(
                    name="Custom", slug="custom-skill", version="1.0.0", trigger="custom"
                ),
                body="Step 1.",
            ).render_markdown(),
            encoding="utf-8",
        )
        assert await local_reg.sync_from_disk(activate_bundled=True) == 1
        md_file.write_text(
            md_file.read_text(encoding="utf-8") + "\nEdited manually.", encoding="utf-8"
        )
        assert await local_reg.sync_from_disk(activate_bundled=True) == 1
        updated = await storage.get_skill("custom-skill", "1.0.0")
        assert updated is not None
        assert updated.status == SkillStatus.CANDIDATE
    finally:
        await storage.close()
