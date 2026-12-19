"""Per-task budget enforcement across steps, tokens, wall-clock time, and USD cost."""

from __future__ import annotations

import time

from nomad.core.errors import BudgetExceededError
from nomad.core.models import BudgetUsage, TaskBudget


class BudgetEnforcer:
    """Tracks cumulative task usage and halts execution before limits are exceeded."""

    def __init__(self, budget: TaskBudget, usage: BudgetUsage | None = None) -> None:
        self._budget = budget
        self._usage = usage.model_copy() if usage is not None else BudgetUsage()
        self._base_wall_clock = self._usage.wall_clock_s
        self._started = time.perf_counter()

    @property
    def usage(self) -> BudgetUsage:
        elapsed = time.perf_counter() - self._started
        self._usage.wall_clock_s = round(self._base_wall_clock + elapsed, 4)
        return self._usage.model_copy()

    def record_step(self) -> None:
        self._usage.steps += 1

    def record_model_usage(self, input_tokens: int, output_tokens: int, cost_usd: float) -> None:
        self._usage.input_tokens += max(0, input_tokens)
        self._usage.output_tokens += max(0, output_tokens)
        self._usage.cost_usd = round(self._usage.cost_usd + max(0.0, cost_usd), 8)

    def check(self) -> None:
        """Raise BudgetExceededError if any configured limit has been reached."""
        snapshot = self.usage
        if snapshot.steps > self._budget.max_steps:
            raise BudgetExceededError(
                "steps",
                self._budget.max_steps,
                snapshot.steps,
                self.format_summary(),
            )
        if snapshot.total_tokens > self._budget.max_tokens:
            raise BudgetExceededError(
                "tokens",
                self._budget.max_tokens,
                snapshot.total_tokens,
                self.format_summary(),
            )
        if snapshot.wall_clock_s > self._budget.max_wall_clock_s:
            raise BudgetExceededError(
                "wall_clock_s",
                self._budget.max_wall_clock_s,
                snapshot.wall_clock_s,
                self.format_summary(),
            )
        if snapshot.cost_usd > self._budget.max_cost_usd:
            raise BudgetExceededError(
                "cost_usd",
                self._budget.max_cost_usd,
                snapshot.cost_usd,
                self.format_summary(),
            )

    def format_summary(self) -> str:
        u = self.usage
        return (
            f"steps={u.steps}/{self._budget.max_steps}, "
            f"tokens={u.total_tokens}/{self._budget.max_tokens}, "
            f"time={u.wall_clock_s:.2f}s/{self._budget.max_wall_clock_s:.2f}s, "
            f"cost=${u.cost_usd:.4f}/${self._budget.max_cost_usd:.4f}"
        )
