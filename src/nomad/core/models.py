"""Canonical Pydantic v2 domain models for NOMAD."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from nomad.core.ids import new_id, utc_now


class TaskStatus(StrEnum):
    """Lifecycle states for a task."""

    QUEUED = "queued"
    PLANNING = "planning"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    VERIFYING = "verifying"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED}
)


class RiskTier(StrEnum):
    """Policy risk tiers (enforced in Phase 2, modeled here for consistency)."""

    AUTO_ALLOW = "auto_allow"
    ASK_ONCE_PER_SESSION = "ask_once_per_session"
    ALWAYS_ASK = "always_ask"
    FORBIDDEN = "forbidden"


class TraceKind(StrEnum):
    """Recorded trace event categories."""

    TASK_STATE = "task.state"
    MEMORY_RETRIEVE = "memory.retrieve"
    SKILL_RETRIEVE = "skill.retrieve"
    MODEL_CALL = "model.call"
    TOOL_CALL = "tool.call"
    POLICY_DECISION = "policy.decision"
    APPROVAL_EVENT = "approval.event"
    SANDBOX_EXEC = "sandbox.exec"
    VERIFY_RESULT = "verify.result"
    SKILL_REFLECT = "skill.reflect"
    BUDGET_CHECK = "budget.check"
    ERROR = "error"


class TaskBudget(BaseModel):
    """Hard per-task execution budget."""

    max_steps: int = Field(default=25, ge=1)
    max_tokens: int = Field(default=120_000, ge=1)
    max_wall_clock_s: float = Field(default=300.0, gt=0)
    max_cost_usd: float = Field(default=1.00, ge=0)


class BudgetUsage(BaseModel):
    """Cumulative resource consumption for a task."""

    steps: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    wall_clock_s: float = Field(default=0.0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class TaintTag(BaseModel):
    """Tracks untrusted data sources entering task context."""

    source_kind: Literal["web", "file", "email", "tool_output", "external_msg"]
    source_ref: str
    injection_flagged: bool = False
    detector_reasons: list[str] = Field(default_factory=list)


class PlanStep(BaseModel):
    """One decomposed step in a task plan."""

    id: str
    title: str
    description: str
    depends_on: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    status: Literal["pending", "running", "done", "failed", "skipped"] = "pending"
    output_summary: str | None = None


class Task(BaseModel):
    """Persistent task record."""

    id: UUID = Field(default_factory=new_id)
    user_id: str
    channel_id: str = "cli"
    channel_thread_id: str | None = None
    goal: str
    success_criteria: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.QUEUED
    dry_run: bool = False
    budget: TaskBudget = Field(default_factory=TaskBudget)
    usage: BudgetUsage = Field(default_factory=BudgetUsage)
    plan: list[PlanStep] = Field(default_factory=list)
    parent_task_id: UUID | None = None
    error_reason: str | None = None
    result_summary: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ToolCall(BaseModel):
    """Normalized tool call requested by a model."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Normalized result returned from executing a tool."""

    tool_call_id: str
    tool_name: str
    ok: bool
    output: str
    error: str | None = None
    latency_ms: float = 0.0
    untrusted: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    """Provider-neutral conversation message."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    untrusted: bool = False


class ModelResponse(BaseModel):
    """Normalized model generation response."""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    finish_reason: str | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class PolicyDecision(BaseModel):
    """Recorded policy verdict for a single tool invocation."""

    id: UUID = Field(default_factory=new_id)
    task_id: UUID
    step_seq: int
    tool_name: str
    args_digest: str
    risk_tier: RiskTier
    effect: Literal["allow", "require_approval", "deny"]
    taint_escalated: bool = False
    matched_rules: list[str] = Field(default_factory=list)
    reason: str
    decided_at: datetime = Field(default_factory=utc_now)


class TaskCheckpoint(BaseModel):
    """Recoverable snapshot persisted after every state transition and step."""

    id: UUID = Field(default_factory=new_id)
    task_id: UUID
    seq: int = Field(ge=0)
    status: TaskStatus
    plan: list[PlanStep] = Field(default_factory=list)
    messages: list[Message] = Field(default_factory=list)
    taint_state: list[TaintTag] = Field(default_factory=list)
    usage: BudgetUsage = Field(default_factory=BudgetUsage)
    idempotency_keys: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class TraceEvent(BaseModel):
    """Single immutable observability & replay record."""

    id: UUID = Field(default_factory=new_id)
    task_id: UUID
    span_id: str
    parent_span_id: str | None = None
    seq: int = Field(ge=0)
    kind: TraceKind
    data: dict[str, Any] = Field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)


class SandboxResult(BaseModel):
    """Output from a sandboxed command execution."""

    backend: Literal["docker", "local_dev"]
    command: str
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    latency_ms: float = 0.0
    truncated: bool = False


class ApprovalRequest(BaseModel):
    """Pending or decided human approval for a policy-gated tool call."""

    id: UUID = Field(default_factory=new_id)
    task_id: UUID
    policy_decision_id: UUID
    user_id: str
    channel_id: str
    tool_name: str
    summary: str
    args_preview: dict[str, Any] = Field(default_factory=dict)
    risk_tier: RiskTier
    taint_context: list[TaintTag] = Field(default_factory=list)
    status: Literal["pending", "approved", "denied", "expired"] = "pending"
    scope: Literal["once", "session"] = "once"
    decided_by: str | None = None
    decided_at: datetime | None = None
    expires_at: datetime = Field(default_factory=utc_now)


class FileSnapshot(BaseModel):
    """Reversible pre-mutation backup metadata for `write_file` / `delete_file`."""

    id: UUID = Field(default_factory=new_id)
    task_id: UUID
    step_seq: int
    path: str
    existed_before: bool
    backup_blob_path: str | None = None
    sha256_before: str | None = None
    sha256_after: str | None = None
    reverted: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class AuditEntry(BaseModel):
    """Append-only SHA-256 hash-chained audit record."""

    seq: int = Field(ge=0)
    id: UUID = Field(default_factory=new_id)
    task_id: UUID | None = None
    user_id: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    entry_hash: str
    created_at: datetime = Field(default_factory=utc_now)


class UserIdentity(BaseModel):
    """Maps a channel-specific sender identity to an NOMAD user with deny-by-default allowlist."""

    user_id: str
    channel_type: str
    external_id: str
    display_name: str | None = None
    allowed: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class EpisodicMemory(BaseModel):
    """Summary of what happened during a past task."""

    id: UUID = Field(default_factory=new_id)
    user_id: str
    task_id: UUID | None = None
    summary: str
    key_events: list[str] = Field(default_factory=list)
    outcome: Literal["success", "partial", "failure"] = "success"
    embedding: list[float] | None = None
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    consolidated_into: UUID | None = None
    access_count: int = Field(default=0, ge=0)
    last_accessed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class SemanticMemory(BaseModel):
    """Durable fact or preference with provenance and superseding history."""

    id: UUID = Field(default_factory=new_id)
    user_id: str
    subject: str
    predicate: str
    object_value: str
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    provenance_task_id: UUID | None = None
    provenance_excerpt: str = ""
    embedding: list[float] | None = None
    status: Literal["active", "superseded", "deleted"] = "active"
    superseded_by: UUID | None = None
    valid_from: datetime = Field(default_factory=utc_now)
    valid_until: datetime | None = None
    last_accessed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class SkillStatus(StrEnum):
    """Lifecycle states for procedural skills."""

    CANDIDATE = "candidate"
    VERIFYING = "verifying"
    ACTIVE = "active"
    DEMOTED = "demoted"
    RETIRED = "retired"


class SkillMetrics(BaseModel):
    """Rolling runtime metrics tracked per skill version."""

    total_uses: int = Field(default=0, ge=0)
    successes: int = Field(default=0, ge=0)
    recent_outcomes: list[bool] = Field(default_factory=list)
    rolling_success_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    avg_cost_usd: float = Field(default=0.0, ge=0.0)
    avg_latency_ms: float = Field(default=0.0, ge=0.0)
    last_used_at: datetime | None = None
    failure_patterns: list[str] = Field(default_factory=list)


class SkillRecord(BaseModel):
    """DB index record for a versioned Markdown+YAML skill."""

    id: UUID = Field(default_factory=new_id)
    slug: str
    version: str
    status: SkillStatus = SkillStatus.CANDIDATE
    file_path: str
    content_hash: str
    trigger_description: str
    required_tools: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    source_task_id: UUID | None = None
    parent_version: str | None = None
    verification_score: float | None = None
    metrics: SkillMetrics = Field(default_factory=SkillMetrics)
    embedding: list[float] | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
