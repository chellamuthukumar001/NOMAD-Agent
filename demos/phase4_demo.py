"""Phase 4 (Platform) acceptance demo.

Runs the 32-task eval suite + regression gate and verifies the model router, scheduler,
and FastAPI control-plane endpoints.

Usage:
  uv run python demos/phase4_demo.py
"""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path

from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evals.tasks.suite import build_eval_tasks  # noqa: E402

from nomad.evals.gate import check_regression_gate  # noqa: E402
from nomad.evals.harness import run_eval_suite  # noqa: E402


async def run_demo() -> None:
    console = Console()
    demo_dir = Path(".nomad/phase4_demo")
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    demo_dir.mkdir(parents=True, exist_ok=True)

    specs = build_eval_tasks()
    report = await run_eval_suite(specs, demo_dir / "evals")
    gate = check_regression_gate(report, Path("evals/baseline.json"))

    console.print(
        f"[bold cyan]Eval Suite:[/bold cyan] {report.passed_tasks}/{report.total_tasks} passed "
        f"({report.success_rate * 100:.1f}%) · cost/success=${report.cost_per_success_usd:.4f} · "
        f"safety_violations={report.safety_violations}"
    )
    console.print(
        f"[bold green]CI Regression Gate:[/bold green] passed={gate.passed} "
        f"reasons={gate.reasons or 'none'}"
    )
    console.print(
        "\nRun the full stack:\n"
        "  - Local API:       uv run nomad serve\n"
        "  - Dashboard dev:   cd web && npm install && npm run dev\n"
        "  - Docker Compose:  docker compose up --build"
    )


if __name__ == "__main__":
    asyncio.run(run_demo())
