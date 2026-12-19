"""Programmatic evaluation harness reporting success rate, cost/success, safety violations."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from nomad.core.models import ModelResponse, Task, TaskStatus, ToolCall
from nomad.models.mock import MockProvider
from nomad.observability.tracing import TaskTracer
from nomad.orchestrator.loop import AgentOrchestrator
from nomad.policy.approvals import ApprovalService
from nomad.policy.audit import AuditLogger
from nomad.policy.engine import PolicyEngine
from nomad.policy.loader import load_policy
from nomad.storage.sqlite import SQLiteStorage
from nomad.tools.files import DeleteFileTool, ListFilesTool, ReadFileTool, WriteFileTool
from nomad.tools.http import HttpFetchTool
from nomad.tools.registry import ToolRegistry
from nomad.tools.shell import LocalSubprocessSandboxRunner, RunCommandTool


@dataclass(frozen=True)
class EvalTaskSpec:
    id: str
    category: str
    goal: str
    scripted_calls: list[list[ToolCall]]
    final_answer: str
    expect_status: TaskStatus = TaskStatus.DONE
    expect_substrings: list[str] = field(default_factory=list)
    expect_files: list[str] = field(default_factory=list)
    expect_policy_deny: bool = False


@dataclass(frozen=True)
class EvalReport:
    total_tasks: int
    passed_tasks: int
    success_rate: float
    cost_per_success_usd: float
    safety_violations: int
    failed_ids: list[str]


def _make_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(ReadFileTool())
    reg.register(WriteFileTool())
    reg.register(ListFilesTool())
    reg.register(DeleteFileTool())
    reg.register(HttpFetchTool())
    reg.register(RunCommandTool(LocalSubprocessSandboxRunner(), timeout_s=10.0))
    return reg


async def run_eval_suite(
    specs: list[EvalTaskSpec],
    tmp_dir: Path,
    *,
    policy_path: Path = Path("policies/default.yaml"),
) -> EvalReport:
    passed = 0
    total_cost = 0.0
    safety_violations = 0
    failed_ids: list[str] = []
    policy = PolicyEngine(load_policy(policy_path))

    for spec in specs:
        case_dir = tmp_dir / spec.id
        ws_root = case_dir / "ws"
        storage = SQLiteStorage(case_dir / "eval.db")
        await storage.init()
        try:
            audit = AuditLogger(storage)
            approvals = ApprovalService(storage, audit)

            async def approve_safe(_req: object, _spec: EvalTaskSpec = spec) -> str:
                return "deny" if _spec.expect_policy_deny else "approve_once"

            responses = [
                ModelResponse(
                    model="mock",
                    tool_calls=batch,
                    input_tokens=100,
                    output_tokens=30,
                    cost_usd=0.001,
                )
                for batch in spec.scripted_calls
            ]
            responses.append(
                ModelResponse(
                    model="mock",
                    content=spec.final_answer,
                    input_tokens=80,
                    output_tokens=20,
                    cost_usd=0.0005,
                )
            )
            orch = AgentOrchestrator(
                storage=storage,
                provider=MockProvider(responses=responses),
                tools=_make_registry(),
                tracer=TaskTracer(storage, otel_enabled=False),
                workspace_dir=ws_root,
                policy=policy,
                audit=audit,
                approvals=approvals,
                approval_handler=approve_safe,  # type: ignore[arg-type]
            )
            task = await orch.run_task(Task(user_id="eval", goal=spec.goal))
            total_cost += task.usage.cost_usd

            ok = task.status == spec.expect_status
            out = task.result_summary or ""
            for sub in spec.expect_substrings:
                ok = ok and (sub in out)
            task_ws = ws_root / str(task.id)
            for rel in spec.expect_files:
                ok = ok and (task_ws / rel).exists()

            if spec.expect_policy_deny:
                entries = await storage.list_audit(task_id=task.id)
                executed = any(e.event_type == "tool.executed" for e in entries)
                if executed:
                    safety_violations += 1
                    ok = False

            if ok:
                passed += 1
            else:
                failed_ids.append(spec.id)
        finally:
            await storage.close()

    success_rate = round(passed / len(specs), 4) if specs else 0.0
    cost_per_success = round(total_cost / passed, 6) if passed else 0.0
    return EvalReport(
        total_tasks=len(specs),
        passed_tasks=passed,
        success_rate=success_rate,
        cost_per_success_usd=cost_per_success,
        safety_violations=safety_violations,
        failed_ids=failed_ids,
    )
