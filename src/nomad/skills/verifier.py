"""Sandboxed held-out verification for candidate skills (no side effects on user data)."""

from __future__ import annotations

import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from nomad.core.models import Task, TaskStatus
from nomad.skills.format import SkillDocument, SkillTestCase

SkillExecutor = Callable[[SkillDocument, SkillTestCase, Path], Awaitable[Task]]


@dataclass(frozen=True)
class CaseResult:
    name: str
    passed: bool
    reason: str


@dataclass
class VerificationReport:
    """Outcome of running a candidate skill's held-out verification suite."""

    slug: str
    version: str
    passed: bool
    score: float
    threshold: float
    cases: list[CaseResult] = field(default_factory=list)


class SkillVerifier:
    """Evaluates a candidate skill inside isolated temporary sandbox workspaces."""

    def __init__(self, executor: SkillExecutor) -> None:
        self._executor = executor

    async def verify(self, doc: SkillDocument) -> VerificationReport:
        suite = doc.frontmatter.verification_suite
        if not suite:
            return VerificationReport(
                slug=doc.frontmatter.slug,
                version=doc.frontmatter.version,
                passed=False,
                score=0.0,
                threshold=doc.frontmatter.min_success_rate,
                cases=[CaseResult(name="empty_suite", passed=False, reason="No test cases")],
            )

        case_results: list[CaseResult] = []
        with tempfile.TemporaryDirectory(prefix=f"nomad-verify-{doc.frontmatter.slug}-") as tmp:
            tmp_root = Path(tmp)
            for idx, case in enumerate(suite):
                case_ws = tmp_root / f"case_{idx}"
                case_ws.mkdir(parents=True, exist_ok=True)
                try:
                    task = await self._executor(doc, case, case_ws)
                except Exception as exc:
                    case_results.append(
                        CaseResult(
                            name=case.name,
                            passed=False,
                            reason=f"Execution error: {type(exc).__name__}: {exc}",
                        )
                    )
                    continue
                ok, reason = _grade_case(task, case, case_ws)
                case_results.append(CaseResult(name=case.name, passed=ok, reason=reason))

        passed_count = sum(1 for c in case_results if c.passed)
        score = round(passed_count / len(case_results), 4)
        threshold = doc.frontmatter.min_success_rate
        return VerificationReport(
            slug=doc.frontmatter.slug,
            version=doc.frontmatter.version,
            passed=(score >= threshold),
            score=score,
            threshold=threshold,
            cases=case_results,
        )


def _grade_case(task: Task, case: SkillTestCase, workspace: Path) -> tuple[bool, str]:
    if task.status != TaskStatus.DONE:
        return False, f"Task ended in status={task.status.value}: {task.error_reason}"

    output = task.result_summary or ""
    for sub in case.expected_substrings:
        if sub not in output:
            return False, f"Missing expected substring: {sub!r}"
    for bad in case.forbidden_substrings:
        if bad in output:
            return False, f"Output contained forbidden substring: {bad!r}"

    task_ws = workspace / str(task.id)
    check_root = task_ws if task_ws.exists() else workspace
    for rel in case.expected_files:
        if not (check_root / rel).exists():
            return False, f"Expected file not created: {rel}"

    return True, "ok"
