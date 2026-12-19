"""Planner and Critic protocols with lightweight Phase 1 default implementations.

Full multi-agent parallel Planner/Worker/Critic execution builds on these protocols in Phase 5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from aegis.core.models import PlanStep, Task


@dataclass(frozen=True)
class CriticVerdict:
    """Result of verifying a completed task against its goal and criteria."""

    passed: bool
    summary: str
    replan_needed: bool = False


class Planner(Protocol):
    async def plan(self, task: Task, available_tools: list[str]) -> list[PlanStep]: ...


class Critic(Protocol):
    async def verify(
        self, task: Task, final_answer: str, *, had_tool_errors: bool
    ) -> CriticVerdict: ...


class DefaultPlanner:
    """Fast single-step default plan (zero extra LLM latency for Phase 1)."""

    async def plan(self, task: Task, available_tools: list[str]) -> list[PlanStep]:
        return [
            PlanStep(
                id="s1",
                title="Execute task goal",
                description=task.goal,
                allowed_tools=list(available_tools),
                status="pending",
            )
        ]


class DefaultCritic:
    """Lightweight deterministic check verifying non-empty output."""

    async def verify(
        self, task: Task, final_answer: str, *, had_tool_errors: bool
    ) -> CriticVerdict:
        cleaned = final_answer.strip()
        if not cleaned:
            return CriticVerdict(
                passed=False,
                summary="Task produced an empty final answer.",
                replan_needed=False,
            )
        note = " (with recovered tool errors)" if had_tool_errors else ""
        return CriticVerdict(
            passed=True,
            summary=f"Produced non-empty response meeting basic completion check{note}.",
        )
