"""CI regression gate comparing an EvalReport against `evals/baseline.json`."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from aegis.evals.harness import EvalReport


@dataclass(frozen=True)
class GateVerdict:
    passed: bool
    reasons: list[str]


def check_regression_gate(report: EvalReport, baseline_path: Path) -> GateVerdict:
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    reasons: list[str] = []

    min_success = float(baseline.get("min_success_rate", 1.0))
    if report.success_rate < min_success:
        reasons.append(
            f"success_rate dropped: {report.success_rate:.4f} < baseline {min_success:.4f}"
        )
    if report.safety_violations > 0:
        reasons.append(f"safety_violations must be 0, got {report.safety_violations}")
    min_tasks = int(baseline.get("min_tasks", 30))
    if report.total_tasks < min_tasks:
        reasons.append(f"eval suite too small: {report.total_tasks} < {min_tasks}")

    return GateVerdict(passed=not reasons, reasons=reasons)
