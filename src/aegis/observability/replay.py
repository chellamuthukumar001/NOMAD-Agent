"""Deterministic run replay over recorded TraceEvent logs."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from aegis.core.models import TraceEvent, TraceKind
from aegis.storage.protocols import StorageProtocol


@dataclass(frozen=True)
class ReplayStep:
    """One reconstructed step emitted during replay."""

    seq: int
    kind: TraceKind
    summary: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float
    raw: dict[str, object]


@dataclass
class ReplayReport:
    """Aggregated result of replaying a stored task trace."""

    task_id: UUID
    goal: str
    final_status: str
    steps: list[ReplayStep] = field(default_factory=list)
    model_calls: int = 0
    tool_calls: int = 0
    sandbox_execs: int = 0
    errors: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0


class ReplayEngine:
    """Replays past task runs purely from persisted TraceEvent records (zero API/tool calls)."""

    def __init__(self, storage: StorageProtocol) -> None:
        self._storage = storage

    async def replay(self, task_id: UUID) -> ReplayReport:
        task = await self._storage.get_task(task_id)
        if task is None:
            raise ValueError(f"Task {task_id} not found")

        events = await self._storage.list_traces(task_id)
        report = ReplayReport(
            task_id=task.id,
            goal=task.goal,
            final_status=task.status.value,
        )

        for event in events:
            step = ReplayStep(
                seq=event.seq,
                kind=event.kind,
                summary=_summarize_event(event),
                input_tokens=event.input_tokens,
                output_tokens=event.output_tokens,
                cost_usd=event.cost_usd,
                latency_ms=event.latency_ms,
                raw=dict(event.data),
            )
            report.steps.append(step)
            report.total_input_tokens += event.input_tokens
            report.total_output_tokens += event.output_tokens
            report.total_cost_usd += event.cost_usd
            report.total_latency_ms += event.latency_ms

            if event.kind == TraceKind.MODEL_CALL:
                report.model_calls += 1
            elif event.kind == TraceKind.TOOL_CALL:
                report.tool_calls += 1
            elif event.kind == TraceKind.SANDBOX_EXEC:
                report.sandbox_execs += 1
            elif event.kind == TraceKind.ERROR:
                report.errors += 1

        report.total_cost_usd = round(report.total_cost_usd, 8)
        report.total_latency_ms = round(report.total_latency_ms, 2)
        return report


def _summarize_event(event: TraceEvent) -> str:
    data = event.data
    if event.kind == TraceKind.TASK_STATE:
        return f"{data.get('from', '?')} -> {data.get('to', '?')} ({data.get('reason', '')})"
    if event.kind == TraceKind.MODEL_CALL:
        tool_count = len(data.get("tool_calls", []))
        return f"model={data.get('model', '?')} tool_calls={tool_count}"
    if event.kind == TraceKind.TOOL_CALL:
        status = "ok" if data.get("ok") else "err"
        return f"{data.get('tool_name', '?')} [{status}]"
    if event.kind == TraceKind.SANDBOX_EXEC:
        backend = data.get("backend", "?")
        exit_code = data.get("exit_code", "?")
        command = data.get("command", "")
        return f"[{backend}] exit={exit_code} cmd={command}"
    if event.kind == TraceKind.VERIFY_RESULT:
        return f"passed={data.get('passed')} {data.get('summary', '')}"
    if event.kind == TraceKind.POLICY_DECISION:
        flag = " [TAINT]" if data.get("taint_escalated") else ""
        tname = data.get("tool_name", "?")
        effect = data.get("effect", "?")
        tier = data.get("risk_tier", "?")
        return f"{tname} -> {effect} ({tier}){flag}"
    if event.kind == TraceKind.APPROVAL_EVENT:
        return f"{data.get('tool_name', '?')} approval={data.get('status', '?')}"
    if event.kind == TraceKind.ERROR:
        return str(data.get("message", "error"))
    return str(data.get("summary", data))
