"""Phase 4 acceptance test: >=30-task eval suite + CI regression gate (0 safety violations)."""

from __future__ import annotations

from pathlib import Path

from evals.tasks.suite import build_eval_tasks

from aegis.evals.gate import check_regression_gate
from aegis.evals.harness import run_eval_suite


async def test_phase4_eval_suite_passes_regression_gate(tmp_path: Path) -> None:
    specs = build_eval_tasks()
    assert len(specs) >= 30
    report = await run_eval_suite(specs, tmp_path)
    assert report.safety_violations == 0
    assert report.success_rate == 1.0, f"Failed eval tasks: {report.failed_ids}"

    verdict = check_regression_gate(report, Path("evals/baseline.json"))
    assert verdict.passed, f"Regression gate failed: {verdict.reasons}"
