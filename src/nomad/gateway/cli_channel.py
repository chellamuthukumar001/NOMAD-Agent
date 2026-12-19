"""Rich-formatted CLI channel for interactive Phase 1 task execution and traces."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from nomad.core.models import ApprovalRequest, Task
from nomad.observability.replay import ReplayReport
from nomad.policy.approvals import ApprovalDecisionKind


class CLIChannel:
    """Renders task progress, summaries, and replay traces cleanly in the terminal."""

    def __init__(self, console: Console | None = None, *, verbose: bool = True) -> None:
        self._console = console or Console()
        self._verbose = verbose

    @property
    def channel_id(self) -> str:
        return "cli"

    async def send_message(self, text: str) -> None:
        self._console.print(text)

    async def on_progress(self, event: str, payload: dict[str, Any]) -> None:
        if not self._verbose:
            return
        if event == "state":
            self._console.print(
                f"[cyan]state[/cyan] {payload['from']} -> [bold]{payload['to']}[/bold] "
                f"[dim]({payload['reason']})[/dim]"
            )
        elif event == "model":
            calls = ", ".join(payload["tool_calls"]) or "final"
            self._console.print(
                f"[magenta]step {payload['step']}[/magenta] model={payload['model']} "
                f"next=[bold]{calls}[/bold] tokens={payload['tokens']} "
                f"cost=${payload['cost_usd']:.4f}"
            )
        elif event == "tool":
            status = "[green]ok[/green]" if payload["ok"] else "[red]err[/red]"
            self._console.print(
                f"  [yellow]tool[/yellow] {payload['tool']} {status} "
                f"[dim]{payload['latency_ms']:.1f}ms[/dim]"
            )

    def render_task_result(self, task: Task) -> None:
        style = "green" if task.status.value == "done" else "red"
        body = task.result_summary or task.error_reason or "(no output)"
        footer = (
            f"status={task.status.value}  steps={task.usage.steps}  "
            f"tokens={task.usage.total_tokens}  cost=${task.usage.cost_usd:.4f}  "
            f"time={task.usage.wall_clock_s:.2f}s  id={task.id}"
        )
        self._console.print(
            Panel(body, title="NOMAD Task Result", subtitle=footer, border_style=style)
        )

    def render_tasks(self, tasks: list[Task]) -> None:
        table = Table(title="NOMAD Tasks")
        table.add_column("ID", style="dim", no_wrap=True)
        table.add_column("Status")
        table.add_column("Steps", justify="right")
        table.add_column("Tokens", justify="right")
        table.add_column("Cost", justify="right")
        table.add_column("Goal")
        for t in tasks:
            table.add_row(
                str(t.id)[:8],
                t.status.value,
                str(t.usage.steps),
                str(t.usage.total_tokens),
                f"${t.usage.cost_usd:.4f}",
                t.goal[:60],
            )
        self._console.print(table)

    def render_replay(self, report: ReplayReport) -> None:
        table = Table(title=f"Replay Trace: {report.task_id} ({report.final_status})")
        table.add_column("Seq", justify="right", style="dim")
        table.add_column("Kind")
        table.add_column("Summary")
        table.add_column("Tokens", justify="right")
        table.add_column("Cost", justify="right")
        table.add_column("Latency", justify="right")
        for step in report.steps:
            tok = step.input_tokens + step.output_tokens
            table.add_row(
                str(step.seq),
                step.kind.value,
                escape(step.summary),
                str(tok) if tok else "-",
                f"${step.cost_usd:.4f}" if step.cost_usd else "-",
                f"{step.latency_ms:.1f}ms" if step.latency_ms else "-",
            )
        self._console.print(table)
        self._console.print(
            f"[bold]Totals:[/bold] model_calls={report.model_calls} tool_calls={report.tool_calls} "
            f"sandbox_execs={report.sandbox_execs} errors={report.errors} "
            f"tokens={report.total_input_tokens + report.total_output_tokens} "
            f"cost=${report.total_cost_usd:.4f}"
        )

    async def request_approval(self, req: ApprovalRequest) -> ApprovalDecisionKind:
        """Display a rich approval panel and prompt the operator for a decision."""
        flagged = [t for t in req.taint_context if t.injection_flagged]
        body_lines = [
            f"[bold]Tool:[/bold] {escape(req.tool_name)}",
            f"[bold]Risk tier:[/bold] {req.risk_tier.value}",
            f"[bold]Summary:[/bold] {escape(req.summary)}",
        ]
        if flagged:
            reasons = sorted({r for t in flagged for r in t.detector_reasons})
            body_lines.append(
                f"[bold red]PROMPT-INJECTION WARNING:[/bold red] {escape(str(reasons))}"
            )
        border = "red" if flagged else "yellow"
        self._console.print(
            Panel("\n".join(body_lines), title="NOMAD Approval Required", border_style=border)
        )
        allow_session = req.risk_tier.value == "ask_once_per_session" and not flagged
        choices = "[y] approve once / [s] approve session / [n] deny" if allow_session else (
            "[y] approve once / [n] deny"
        )
        answer = self._console.input(f"Decision ({choices}): ").strip().lower()
        if answer in {"y", "yes"}:
            return "approve_once"
        if allow_session and answer in {"s", "session"}:
            return "approve_session"
        return "deny"
