"""Multi-agent Planner / Parallel Worker / Critic orchestration built on Phase 1 protocols."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from nomad.core.models import Message, PlanStep, Task
from nomad.models.protocol import ModelProvider
from nomad.models.structured import generate_structured
from nomad.orchestrator.roles import CriticVerdict


class _PlanSchema(BaseModel):
    steps: list[PlanStep] = Field(min_length=1)


class _CriticSchema(BaseModel):
    passed: bool
    summary: str
    replan_needed: bool = False


class LLMPlanner:
    """Decomposes a goal into a dependency DAG of narrow-tool-scope PlanSteps."""

    def __init__(self, provider: ModelProvider, *, model: str | None = None) -> None:
        self._provider = provider
        self._model = model

    async def plan(self, task: Task, available_tools: list[str]) -> list[PlanStep]:
        messages = [
            Message(
                role="system",
                content=(
                    "Decompose the user's goal into minimal ordered/parallelizable PlanSteps. "
                    "Assign each step ONLY the narrowest `allowed_tools` it needs from the "
                    f"available list: {available_tools}."
                ),
            ),
            Message(role="user", content=task.goal),
        ]
        parsed, _, _, _ = await generate_structured(
            self._provider, messages, _PlanSchema, model=self._model
        )
        allowed_set = set(available_tools)
        for step in parsed.steps:
            # Never allow the planner to invent unregistered tools.
            step.allowed_tools = [t for t in step.allowed_tools if t in allowed_set]
        return parsed.steps


class LLMCritic:
    """Verifies final task output against original goal and success criteria."""

    def __init__(self, provider: ModelProvider, *, model: str | None = None) -> None:
        self._provider = provider
        self._model = model

    async def verify(
        self, task: Task, final_answer: str, *, had_tool_errors: bool
    ) -> CriticVerdict:
        criteria = "\n".join(f"- {c}" for c in task.success_criteria) or "(none specified)"
        messages = [
            Message(
                role="system",
                content=(
                    "Evaluate strictly whether the final answer satisfies the goal and all "
                    "success criteria. Flag replan_needed=true if key criteria are missing."
                ),
            ),
            Message(
                role="user",
                content=(
                    f"Goal: {task.goal}\n"
                    f"Success criteria:\n{criteria}\n"
                    f"Had tool errors: {had_tool_errors}\n"
                    f"Final answer:\n{final_answer}"
                ),
            ),
        ]
        parsed, _, _, _ = await generate_structured(
            self._provider, messages, _CriticSchema, model=self._model
        )
        return CriticVerdict(
            passed=parsed.passed,
            summary=parsed.summary,
            replan_needed=parsed.replan_needed,
        )


StepWorker = Callable[[PlanStep, dict[str, str]], Awaitable[str]]


@dataclass
class WaveExecutionReport:
    """Summary of parallel DAG execution across worker waves."""

    completed_steps: dict[str, str] = field(default_factory=dict)
    failed_steps: dict[str, str] = field(default_factory=dict)
    waves_executed: int = 0


class ParallelWorkerCoordinator:
    """Executes PlanStep DAG waves concurrently with bounded worker parallelism."""

    def __init__(self, worker: StepWorker, *, max_parallel: int = 4) -> None:
        self._worker = worker
        self._max_parallel = max(1, max_parallel)

    async def execute_plan(self, steps: list[PlanStep]) -> WaveExecutionReport:
        by_id = {s.id: s for s in steps}
        report = WaveExecutionReport()
        sem = asyncio.Semaphore(self._max_parallel)

        while True:
            ready = [
                s
                for s in steps
                if s.status == "pending"
                and all(
                    dep in by_id and by_id[dep].status == "done" for dep in s.depends_on
                )
            ]
            if not ready:
                break

            report.waves_executed += 1

            async def run_step(step: PlanStep) -> None:
                step.status = "running"
                async with sem:
                    try:
                        out = await self._worker(step, dict(report.completed_steps))
                        step.status = "done"
                        step.output_summary = out[:300]
                        report.completed_steps[step.id] = out
                    except Exception as exc:
                        step.status = "failed"
                        msg = f"{type(exc).__name__}: {exc}"
                        step.output_summary = msg[:300]
                        report.failed_steps[step.id] = msg

            async with asyncio.TaskGroup() as group:
                for step in ready:
                    group.create_task(run_step(step))

        return report
