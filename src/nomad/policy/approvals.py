"""Human approval coordinator with session grants and audit trail."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Literal

from nomad.core.ids import utc_now
from nomad.core.models import ApprovalRequest, PolicyDecision, TaintTag
from nomad.observability.logging import redact_data
from nomad.policy.audit import AuditLogger
from nomad.storage.protocols import StorageProtocol

ApprovalDecisionKind = Literal["approve_once", "approve_session", "deny", "expired"]
ApprovalHandler = Callable[[ApprovalRequest], Awaitable[ApprovalDecisionKind]]


class ApprovalService:
    """Creates, dispatches, persists, and audits human approval requests."""

    def __init__(
        self,
        storage: StorageProtocol,
        audit: AuditLogger,
        *,
        timeout_s: float = 300.0,
    ) -> None:
        self._storage = storage
        self._audit = audit
        self._timeout_s = timeout_s
        # Session grants keyed by (task_id_str, tool_name) for ask_once_per_session only.
        self._session_grants: set[tuple[str, str]] = set()

    def has_session_grant(self, task_id: str, tool_name: str) -> bool:
        return (task_id, tool_name) in self._session_grants

    async def request_approval(
        self,
        *,
        decision: PolicyDecision,
        user_id: str,
        channel_id: str,
        arguments: dict[str, object],
        taint_context: list[TaintTag],
        handler: ApprovalHandler,
    ) -> ApprovalRequest:
        summary = _format_summary(decision, arguments, taint_context)
        req = ApprovalRequest(
            task_id=decision.task_id,
            policy_decision_id=decision.id,
            user_id=user_id,
            channel_id=channel_id,
            tool_name=decision.tool_name,
            summary=summary,
            args_preview=redact_data(arguments),
            risk_tier=decision.risk_tier,
            taint_context=list(taint_context),
            status="pending",
            expires_at=utc_now() + timedelta(seconds=self._timeout_s),
        )
        await self._storage.create_approval(req)
        await self._audit.append(
            event_type="approval.requested",
            user_id=user_id,
            task_id=decision.task_id,
            payload={
                "approval_id": str(req.id),
                "tool_name": req.tool_name,
                "risk_tier": req.risk_tier.value,
                "taint_escalated": decision.taint_escalated,
                "summary": summary,
            },
        )

        verdict = await handler(req)
        req.decided_by = user_id
        req.decided_at = utc_now()
        if verdict == "approve_once":
            req.status = "approved"
            req.scope = "once"
        elif verdict == "approve_session":
            req.status = "approved"
            req.scope = "session"
            # Never grant persistent session bypass for taint-escalated or always_ask calls.
            if (
                not decision.taint_escalated
                and decision.risk_tier.value == "ask_once_per_session"
            ):
                self._session_grants.add((str(decision.task_id), decision.tool_name))
        elif verdict == "expired":
            req.status = "expired"
        else:
            req.status = "denied"

        await self._storage.update_approval(req)
        await self._audit.append(
            event_type="approval.decided",
            user_id=user_id,
            task_id=decision.task_id,
            payload={
                "approval_id": str(req.id),
                "tool_name": req.tool_name,
                "status": req.status,
                "scope": req.scope,
                "decided_by": req.decided_by,
            },
        )
        return req


def _format_summary(
    decision: PolicyDecision,
    arguments: dict[str, object],
    taint_context: list[TaintTag],
) -> str:
    arg_str = ", ".join(f"{k}={str(v)[:60]!r}" for k, v in arguments.items())
    base = f"Tool '{decision.tool_name}' ({arg_str}) — {decision.reason}"
    if decision.taint_escalated:
        flagged = [t for t in taint_context if t.injection_flagged]
        if flagged:
            reasons = sorted({r for t in flagged for r in t.detector_reasons})
            return (
                f"{base} [TAINT ESCALATED: injection signals {reasons} from "
                f"{flagged[0].source_ref}]"
            )
        return f"{base} [TAINT ESCALATED: untrusted content present in context]"
    return base
