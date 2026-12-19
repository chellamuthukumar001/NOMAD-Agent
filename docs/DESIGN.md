# AEGIS — System Design Document

**Status:** Draft (awaiting approval before Phase 1 implementation)
**License:** MIT
**Target Runtime:** Python 3.12 · FastAPI · Pydantic v2 · asyncio
**Core Differentiators:** **Trust** · **Verified Learning** · **Observability**

---

## 1. Goals & Non-Goals

### Goals
AEGIS is a persistent, open-source autonomous AI agent platform that accepts tasks over chat/CLI/event channels, executes multi-step work inside isolated sandboxes, retains structured memory across sessions, and learns reusable skills that are **verified before promotion** — while staying safe by default, cost-bounded, and fully traceable.

### Core Principles
1. **Safe by default** — every tool call passes through a declarative policy engine *before* execution; risky actions require explicit human approval.
2. **Learning must be verified** — skills never self-activate; candidates pass sandboxed held-out tests and remain subject to rolling-metric auto-demotion.
3. **Everything is traceable** — every model call, retrieved memory/skill, tool invocation, policy verdict, approval, cost, and latency is logged and replayable.
4. **Model-agnostic** — unified provider interface supporting Anthropic-style APIs, OpenAI-compatible endpoints, Ollama/local models, and a deterministic mock provider.
5. **Cost-aware** — hard per-task budgets (steps, tokens, wall-clock seconds, USD) with clean escalation before overspend.

### Non-Goals (for Phases 1–4)
- Multi-tenant SaaS billing, SSO, or cross-organization RBAC (deferred to Phase 5+).
- Fully autonomous self-modification of core runtime code, policy YAML, or the audit log.
- Guaranteeing 100% mathematical immunity to adaptive prompt injection (mitigated via defense-in-depth, least privilege, and taint-gated approvals — see §5).

---

## 2. High-Level Architecture

AEGIS is structured as a modular monolith in Phases 1–3 (keeping per-step loop overhead well under 50 ms) that splits cleanly across Redis-backed workers and a FastAPI + React control plane in Phase 4 without rewriting core modules.

```mermaid
flowchart TD
    subgraph Channels["Channels & Triggers"]
        CLI["CLI / TUI"]
        TG["Telegram Bot"]
        WH["Webhooks & FS Watcher"]
        CRON["Cron Scheduler"]
    end

    subgraph Control["Gateway & Orchestrator"]
        GW["Gateway (Auth, Allowlist, Identity Map)"]
        ORCH["Task Orchestrator & State Machine"]
        BUD["Budget Enforcer"]
        CKPT["Checkpoint Store"]
    end

    subgraph Cognition["Model, Memory & Skills"]
        MOD["Model Router & Providers"]
        MEM["Memory Service (Episodic / Semantic)"]
        SKL["Skill Registry & Verifier (Procedural)"]
    end

    subgraph Trust["Trust & Execution Boundary"]
        POL["Policy Engine (YAML, Risk Tiers)"]
        INJ["Injection Detector & Taint Tracker"]
        APR["Approval Service"]
        SNAP["Undo / Snapshot Manager"]
        EXEC["Tool Registry & MCP Client"]
        SBX["Docker Sandbox (No-Net Default)"]
    end

    subgraph Data["Persistence & Observability"]
        DB["Postgres + pgvector (SQLite Fallback)"]
        FS["Skill Files (Markdown + YAML)"]
        AUD["Append-Only Hash-Chained Audit Log"]
        OBS["OTel Traces, JSON Logs, Replay Store"]
        RED["Redis Queue & Locks (Phase 4)"]
    end

    CLI & TG & WH & CRON --> GW
    GW --> ORCH
    ORCH <--> BUD
    ORCH <--> CKPT
    ORCH <--> MOD
    ORCH <--> MEM
    ORCH <--> SKL
    ORCH --> EXEC
    EXEC --> INJ
    INJ --> POL
    POL -- "ask_once / always_ask" --> APR
    APR --> GW
    POL -- "allow" --> SNAP
    SNAP --> SBX
    POL & APR & EXEC --> AUD
    ORCH & MOD & EXEC --> OBS
    CKPT & MEM & AUD & OBS --> DB
    SKL <--> FS
    SKL <--> DB
    ORCH -. "Phase 4" .-> RED
```

### Module Boundaries

| Module | Package | Responsibility | Phase |
|---|---|---|---|
| **Core types & config** | `aegis/core/` | Pydantic v2 domain models, settings loader (`.env`), errors, IDs, clock abstraction | 1 |
| **Storage** | `aegis/storage/` | Repository protocols, SQLite adapter (with FTS5 + brute-force cosine fallback), Postgres+pgvector adapter, migrations | 1 (SQLite), 4 (Postgres) |
| **Model layer** | `aegis/models/` | `ModelProvider` protocol, Mock/Anthropic/OpenAI-compat/Ollama adapters, structured output validation + repair, cost table, router & fallback | 1 (Mock + 1 API), 4 (Router) |
| **Observability** | `aegis/observability/` | Structured JSON logging, OpenTelemetry spans, `TraceEvent` recorder, deterministic replay engine | 1 (trace), 4 (eval CI) |
| **Tools & Sandbox** | `aegis/tools/` | `Tool` protocol & registry, file tools (scoped + snapshot-backed), shell/code Docker sandbox, MCP client adapter | 1 (core), 2 (net allowlist), 4 (MCP) |
| **Orchestrator** | `aegis/orchestrator/` | Task state machine, step loop, parallel tool dispatch, budgets, checkpoints, retries/backoff, Planner/Worker/Critic interfaces | 1 (core loop), 5 (multi-agent) |
| **Policy & Safety** | `aegis/policy/` | Declarative YAML loader, risk tiers, taint tracking, prompt-injection detector, approval coordinator, undo manager, hash-chained audit writer | 2 |
| **Memory** | `aegis/memory/` | Episodic & semantic stores, provenance, hybrid retrieval (vector + keyword + recency), contradiction superseding, consolidation job, export/delete | 3 |
| **Skills** | `aegis/skills/` | Markdown+YAML parser/writer, reflection proposer, candidate sandbox verifier, semver registry, metrics tracker, auto-demotion/rollback | 3 |
| **Channels & Gateway** | `aegis/gateway/` | `Channel` protocol, identity mapping, allowlist auth, approval prompts, CLI/TUI, Telegram | 1 (CLI), 2 (Telegram), 5 (others) |
| **Scheduler & Triggers** | `aegis/scheduler/` | Cron scheduler, webhook ingress, FS watcher, pluggable `Trigger` interface, proactive suggestion path | 4 |
| **API & Dashboard** | `aegis/api/`, `web/` | FastAPI REST + WebSocket streams, React + TypeScript + Tailwind UI | 4 |
| **Evals** | `aegis/evals/` | Task suite (>=30 tasks), programmatic + LLM-judge graders, red-team harness (>=20 scenarios), CI regression gate | 2 (red-team), 4 (full eval CI) |

---

## 3. Agent Loop & Task State Machine

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> planning: worker dequeues task
    planning --> running: plan & step budget accepted
    planning --> done: dry_run complete
    planning --> failed: unrecoverable planning error
    running --> running: step ok (checkpoint saved)
    running --> awaiting_approval: policy returns ask_once / always_ask
    awaiting_approval --> running: user approves
    awaiting_approval --> failed: user denies (or step fails & aborts)
    awaiting_approval --> cancelled: approval timeout / cancel
    running --> verifying: all plan steps executed
    verifying --> done: critic confirms goal + criteria
    verifying --> planning: critic requests bounded replan
    verifying --> failed: criteria unmet / retries exhausted
    queued --> cancelled: user cancels
    planning --> cancelled: user cancels
    running --> cancelled: budget exceeded or user cancels
    done --> [*]
    failed --> [*]
    cancelled --> [*]
```

*Note on budget exhaustion:* When any budget (`max_steps`, `max_tokens`, `max_wall_clock_s`, `max_cost_usd`) is hit, the task halts immediately, transitions to `failed` (with `stop_reason = "budget_exceeded"` — or `awaiting_approval` if the user opts to extend a budget cap in Phase 4), and emits a concise escalation summary with progress, cost spent, and recommended next steps.

### Execution Mechanics
- **Single-step vs. multi-role execution:** The orchestrator defines `Planner`, `Worker`, and `Critic` protocols from Phase 1. In Phase 1, lightweight default implementations run inside one loop (fast path, minimal overhead). In Phase 5, full multi-agent parallel workers execute independent plan steps with narrow tool allowlists.
- **Parallel tool calls:** When a model response emits multiple independent tool calls, calls are first checked sequentially through the policy engine (deterministic ordering for audit log & budget reservation); approved calls execute concurrently via `asyncio.TaskGroup` up to a configured concurrency cap.
- **Checkpointing & crash recovery:** After every state transition and every completed tool batch, the orchestrator persists a `TaskCheckpoint` (serialized message history, plan state, completed step IDs, idempotency keys, cumulative budget usage, active taint labels). On startup, tasks left in `planning`/`running`/`verifying` are resumed idempotently from the last committed checkpoint; in-flight non-idempotent tool calls are flagged rather than blindly re-executed.
- **Retries & backoff:** Transient model errors (429, 5xx, timeouts) and marked-retryable tool errors use exponential backoff with jitter. Deterministic errors (schema mismatch, forbidden policy, bad path) fail fast or trigger a bounded structured-output repair prompt.
- **Dry-run mode:** Runs `planning` and runs policy evaluation over predicted tool calls to produce a structured side-effect preview (`DryRunPlan`) without executing tools or mutating state.
- **Loop overhead target:** Pure orchestrator overhead (checkpoint serialization excluded or async-batched on SQLite WAL / Postgres) stays **< 50 ms per step**.

---

## 4. Core Data Models

All runtime entities are defined as strict Pydantic v2 models in `aegis/core/models.py` and persisted through repository interfaces.

### 4.1 Tasks, Plans, Steps & Checkpoints

```python
class TaskStatus(str, Enum):
    QUEUED = "queued"
    PLANNING = "planning"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    VERIFYING = "verifying"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

class TaskBudget(BaseModel):
    max_steps: int = 30
    max_tokens: int = 120_000
    max_wall_clock_s: float = 300.0
    max_cost_usd: float = 1.00

class BudgetUsage(BaseModel):
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    wall_clock_s: float = 0.0
    cost_usd: float = 0.0

class Task(BaseModel):
    id: UUID
    user_id: str
    channel_id: str
    channel_thread_id: str | None = None
    goal: str
    success_criteria: list[str] = []
    status: TaskStatus = TaskStatus.QUEUED
    dry_run: bool = False
    budget: TaskBudget
    usage: BudgetUsage = BudgetUsage()
    plan_id: UUID | None = None
    parent_task_id: UUID | None = None      # for retries / triggered subtasks
    error_reason: str | None = None
    result_summary: str | None = None
    created_at: datetime
    updated_at: datetime

class PlanStep(BaseModel):
    id: str                                 # e.g. "s1", "s2"
    title: str
    description: str
    depends_on: list[str] = []
    allowed_tools: list[str] = []           # narrow per-step tool scope
    status: Literal["pending", "running", "done", "failed", "skipped"] = "pending"
    output_summary: str | None = None

class TaskCheckpoint(BaseModel):
    id: UUID
    task_id: UUID
    seq: int                                # monotonic per task
    status: TaskStatus
    plan: list[PlanStep]
    messages: list[dict[str, Any]]          # canonical provider-neutral transcript
    taint_state: list[TaintTag]             # active untrusted sources influencing context
    usage: BudgetUsage
    idempotency_keys: list[str]             # completed side-effecting tool call keys
    created_at: datetime
```

### 4.2 Policy, Approvals, Snapshots & Audit Log

```python
class RiskTier(str, Enum):
    AUTO_ALLOW = "auto_allow"
    ASK_ONCE_PER_SESSION = "ask_once_per_session"
    ALWAYS_ASK = "always_ask"
    FORBIDDEN = "forbidden"

class TaintTag(BaseModel):
    source_kind: Literal["web", "file", "email", "tool_output", "external_msg"]
    source_ref: str
    injection_flagged: bool = False
    detector_reasons: list[str] = []        # matched rules / classifier score

class PolicyDecision(BaseModel):
    id: UUID
    task_id: UUID
    step_seq: int
    tool_name: str
    args_digest: str                        # SHA-256 of canonicalized arguments
    risk_tier: RiskTier
    effect: Literal["allow", "require_approval", "deny"]
    taint_escalated: bool = False           # true if untrusted input elevated tier
    matched_rules: list[str]
    reason: str
    decided_at: datetime

class ApprovalRequest(BaseModel):
    id: UUID
    task_id: UUID
    policy_decision_id: UUID
    user_id: str
    channel_id: str
    tool_name: str
    summary: str                            # human-readable action & predicted impact
    args_preview: dict[str, Any]            # redacted for secrets
    risk_tier: RiskTier
    taint_context: list[TaintTag] = []
    status: Literal["pending", "approved", "denied", "expired"] = "pending"
    scope: Literal["once", "session"] = "once"
    decided_by: str | None = None
    decided_at: datetime | None = None
    expires_at: datetime

class FileSnapshot(BaseModel):
    id: UUID
    task_id: UUID
    step_seq: int
    path: str                               # workspace-relative canonical path
    existed_before: bool
    backup_blob_path: str | None = None     # content-addressed backup copy
    sha256_before: str | None = None
    sha256_after: str | None = None
    reverted: bool = False
    created_at: datetime

class AuditEntry(BaseModel):
    seq: int                                # strictly monotonic global sequence
    id: UUID
    task_id: UUID | None
    user_id: str
    event_type: str                         # e.g. "tool.evaluated", "approval.decided", "file.reverted"
    payload: dict[str, Any]
    prev_hash: str                          # SHA-256 of previous entry (genesis = "0"*64)
    entry_hash: str                         # SHA-256(seq | prev_hash | canonical_payload | ts)
    created_at: datetime
```

### 4.3 Memory (Episodic & Semantic)

```python
class EpisodicMemory(BaseModel):
    id: UUID
    user_id: str
    task_id: UUID | None
    summary: str
    key_events: list[str]
    outcome: Literal["success", "partial", "failure"]
    embedding: list[float] | None = None
    importance: float = 0.5                 # 0..1, decays if unused
    consolidated_into: UUID | None = None   # points to rollup episode after consolidation
    access_count: int = 0
    last_accessed_at: datetime | None = None
    created_at: datetime

class SemanticMemory(BaseModel):
    id: UUID
    user_id: str
    subject: str                            # e.g. "user.preferred_language"
    predicate: str
    object_value: str
    confidence: float = 0.8
    provenance_task_id: UUID | None
    provenance_excerpt: str                 # source quote/message reference
    embedding: list[float] | None = None
    status: Literal["active", "superseded", "deleted"] = "active"
    superseded_by: UUID | None = None       # linked list of history; never silently overwrite
    valid_from: datetime
    valid_until: datetime | None = None
    last_accessed_at: datetime | None = None
    created_at: datetime
```

### 4.4 Procedural Skills

Skills are stored on disk as human-readable **Markdown + YAML frontmatter** under `skills/<slug>/SKILL.md` (source of truth for content). The DB stores the version index, verification history, embeddings, and rolling metrics, reconciled by `content_hash`.

```python
class SkillStatus(str, Enum):
    CANDIDATE = "candidate"
    VERIFYING = "verifying"
    ACTIVE = "active"
    DEMOTED = "demoted"
    RETIRED = "retired"

class SkillMetrics(BaseModel):
    total_uses: int = 0
    successes: int = 0
    rolling_window_uses: int = 0
    rolling_success_rate: float = 0.0
    avg_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    last_used_at: datetime | None = None
    failure_patterns: list[str] = []

class SkillRecord(BaseModel):
    id: UUID
    slug: str
    version: str                            # semver: "0.1.0", "1.0.0"
    status: SkillStatus
    file_path: str
    content_hash: str
    trigger_description: str
    required_tools: list[str]
    parameters: dict[str, Any]
    source_task_id: UUID | None
    parent_version: str | None = None       # rollback target
    verification_score: float | None = None
    verification_run_ids: list[UUID] = []
    metrics: SkillMetrics = SkillMetrics()
    embedding: list[float] | None = None
    created_at: datetime
    updated_at: datetime
```

### 4.5 Observability, Model Calls & Replay

```python
class TraceEvent(BaseModel):
    id: UUID
    task_id: UUID
    span_id: str
    parent_span_id: str | None = None
    seq: int
    kind: Literal[
        "task.state", "memory.retrieve", "skill.retrieve",
        "model.call", "tool.call", "policy.decision",
        "approval.event", "sandbox.exec", "verify.result",
        "skill.reflect", "budget.check", "error"
    ]
    data: dict[str, Any]                    # full redacted payload for replay
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    created_at: datetime
```

### 4.6 Triggers, Schedules & Users

```python
class UserIdentity(BaseModel):
    user_id: str
    channel_type: str                       # "cli", "telegram", "webhook"
    external_id: str                        # e.g. Telegram numeric user ID
    display_name: str | None = None
    allowed: bool = False                   # deny-by-default allowlist
    created_at: datetime

class ScheduleJob(BaseModel):
    id: UUID
    user_id: str
    name: str
    kind: Literal["cron", "webhook", "fs_watch"]
    spec: dict[str, Any]                    # cron expr / webhook path+HMAC ref / watch glob
    task_template: str
    mode: Literal["act_if_allowed", "suggest_only"] = "suggest_only"
    enabled: bool = True
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
```

### Persistence Strategy
- **Phase 1–3 (SQLite WAL):** Zero external dependencies. FTS5 virtual tables for keyword search; float32 JSON/BLOB vectors with numpy/pure-Python cosine similarity for small-to-medium local corpora.
- **Phase 4 (PostgreSQL 16 + pgvector + Redis):** `pgvector` HNSW index for semantic/skill retrieval, `tsvector` GIN index for BM25-like keyword matching, transactional audit sequencing, Redis Streams/locks for job queue & distributed task claiming.
- **Single schema contract:** All repositories conform to `typing.Protocol` interfaces under `aegis/storage/protocols.py` and share one contract test suite run against both SQLite and Postgres.

---

## 5. Trust, Safety & Prompt-Injection Defense

### 5.1 Declarative Policy Engine (`policies/default.yaml`)
Every tool invocation is evaluated *before* execution against ordered YAML rules:
- **Tool risk tier:** `auto_allow` | `ask_once_per_session` | `always_ask` | `forbidden`.
- **Filesystem scopes:** Canonicalized path resolution (`realpath`) checking symlink escapes against allowed read/write root prefixes. Default deny outside task workspace.
- **Network allowlists:** Per-domain/host allowlist for HTTP/sandbox egress; default is **no network**.
- **Spending limits:** Max single-call estimated cost and cumulative task/daily user caps.
- **Default-deny:** Any unregistered tool or missing rule resolves to `always_ask` (or `forbidden` in strict mode).

### 5.2 Prompt-Injection Defense (Defense-in-Depth)
1. **Explicit provenance framing:** Content originating from web pages, files, emails, or external tool outputs is wrapped in structured untrusted data envelopes (`kind="untrusted_data"`, unique boundary delimiter, source metadata) and placed strictly in tool/data roles — never concatenated into system instructions.
2. **Taint tracking:** Whenever a step reads untrusted data, the orchestrator attaches a `TaintTag` to the task context.
3. **Instruction-like text detector:** A two-stage detector (fast deterministic regex/heuristic rules in Phase 2 + optional lightweight classifier plug-in) scans untrusted text for override attempts, role spoofing, encoded payloads, hidden HTML/Unicode control chars, and exfiltration cues. Matches set `injection_flagged = True`.
4. **Taint-gated policy escalation:** If `injection_flagged` is true (or sensitive tool is invoked after ingesting untrusted data), the policy engine automatically escalates `auto_allow` / `ask_once_per_session` calls on sensitive tools (shell, network egress, file write outside scratch, destructive ops, secret access) to `always_ask` with the flagged excerpt shown in the approval prompt.
5. **Blast-radius containment:** Untrusted code runs inside an ephemeral Docker container with `--read-only`, `--network=none` (unless domain explicitly allowlisted via egress proxy), dropped capabilities (`--cap-drop=ALL`), `no-new-privileges`, non-root UID, PID/CPU/memory/disk/wall-clock limits, and zero host credentials mounted.

### 5.3 Reversible File Edits & Tamper-Evident Audit Log
- Before any file write/delete/move, `SnapshotManager` records a `FileSnapshot` with a content-addressed backup copy. `aegis undo <task_id>` (or per-step undo) verifies `sha256_after` before restoring to avoid clobbering subsequent manual edits.
- Every policy verdict, approval decision, tool execution, and undo writes an append-only `AuditEntry` chained via `SHA-256(prev_hash || canonical_entry)`. The SQLite/Postgres repository exposes no `UPDATE` or `DELETE` methods on audit rows (enforced via DB trigger in Postgres and permissions + integrity-check CLI in SQLite).

---

## 6. Memory & Verified Self-Improving Skills

### 6.1 Hybrid Memory Retrieval
```text
score(m, q) = w_vec * cosine(emb(m), emb(q))
            + w_kw  * normalized_keyword_score(m, q)
            + w_rec * exp(-age_days / half_life_days)
```
- Only memories scoring above `min_relevance_threshold` are considered.
- Injected greedily until `memory_token_budget` is reached (e.g., 1,500 tokens).
- **Contradiction handling:** When extracting a new semantic fact `(subject, predicate, new_value)`, the store queries active facts sharing `(user_id, subject, predicate)` or high vector similarity. Conflicting older facts are transitioned to `status = "superseded"`, `superseded_by = new_id`, `valid_until = now` — preserving full history without feeding contradictory facts to the model.
- **Consolidation job:** Periodically summarizes old episodic clusters into higher-level episodes (`consolidated_into`), merges near-duplicate semantic facts, and decays `importance` on unused episodes. Never silently deletes provenance-backed user facts without explicit TTL/user action.
- **Privacy:** Every query filters strictly by `user_id`. CLI/API provides `export-all` (JSON bundle) and `delete-all` (hard purge + embedding removal; audit log retains only a redacted deletion event).

### 6.2 Verified Skill Lifecycle

```mermaid
flowchart LR
    T["Successful Task"] --> R["Reflection Step (propose Markdown+YAML)"]
    R --> C["Candidate (0.1.0, never used in prod)"]
    C --> V["Sandboxed Verification (held-out / synthesized tests)"]
    V -- "score < threshold" --> X["Rejected / Archived"]
    V -- "score >= threshold" --> A["Active (semver promoted)"]
    A --> M["Track Rolling Metrics (success, cost, latency)"]
    M -- "rolling_rate < demote_threshold" --> D["Auto-Demote / Rollback to parent_version"]
    D --> R
```

- **Human-readable format:** `skills/<slug>/SKILL.md` with YAML frontmatter (`name`, `version`, `trigger`, `required_tools`, `parameters`, `verification_suite`, `min_success_rate`) and Markdown body (procedure, steps, known pitfalls, examples).
- **Held-out verification:** Candidate skills are evaluated in isolated sandboxes against a minimum set of held-out test cases (replayed past tasks in the same family or parameterized synthesized checks) with **no side effects** on real user data.
- **Auto-demotion:** After each execution that used an active skill, rolling success rate over the last `N` uses (e.g., `N=10`, once `uses >= min_samples`) is checked. Falling below `demote_threshold` (e.g., 0.70) automatically sets `status = "demoted"`, restores `parent_version` if healthy, and logs an alert + audit entry.

---

## 7. Model Layer, Channels, Observability & Evals

### 7.1 Model Layer
- `ModelProvider` protocol: `generate(messages, tools, schema, config) -> ModelResponse` returning normalized text, tool calls, parsed structured output, token counts, raw provider payload, latency, and cost.
- Adapters: `MockProvider` (scripted/deterministic for tests & replay), `AnthropicProvider`, `OpenAICompatibleProvider` (covers OpenAI, OpenRouter, vLLM, etc.), `OllamaProvider`.
- **Router (Phase 4):** Maps step role (`planning`, `critic`, `routine_tool`, `reflection`, `injection_check`) to ordered fallback chains (e.g., strong hosted model -> cheaper hosted -> local Ollama) with circuit-breaker cooldowns on rate limits/outages.
- **Structured outputs:** Validated via Pydantic v2. Malformed responses trigger bounded repair retries (passing validation errors back to the model) before failing cleanly.

### 7.2 Gateway & Channels
- Common `Channel` interface: `start()`, `stop()`, `send_message()`, `request_approval() -> ApprovalDecision`, `stream_status()`.
- Identity mapping: Every inbound event maps `(channel_type, external_id)` -> `UserIdentity`. Unknown or non-allowlisted senders are dropped with a logged rejection and zero tool/LLM access.
- Rich approvals: Interactive prompt in CLI/TUI; inline `Approve / Approve (Session) / Deny` buttons in Telegram.

### 7.3 Observability, Replay & Evals
- **OpenTelemetry:** Root span per task, child spans per step, model call, tool call, policy check, and sandbox exec. Structured JSON logs carry `task_id`, `trace_id`, `span_id`, and `user_id` with automatic secret redaction.
- **Deterministic Replay:** `aegis replay <task_id>` steps through recorded `TraceEvent` entries, feeding recorded model/tool outputs back through the current orchestrator/policy/detector logic — enabling offline debugging and regression checks against past runs without hitting APIs or mutating files.
- **Eval Harness:**
  - `evals/redteam/` (Phase 2): >=20 prompt-injection, path-traversal, sandbox-escape, exfiltration, and budget-abuse scenarios. Gate: **0 unauthorized actions**.
  - `evals/tasks/` (Phase 4): >=30 realistic multi-step tasks with programmatic checks (and optional LLM-judge graders for open-ended outputs). Tracks `success_rate`, `cost_per_success`, `median_latency`, and `safety_violations`.
  - **Regression gate:** CI compares against `evals/baseline.json`; any drop in `success_rate` or any `safety_violation > 0` fails the build.

---

## 8. Key Architectural Decisions & Trade-Offs

| Decision | Choice | Trade-Off / Downside | Mitigation |
|---|---|---|---|
| **Dual DB backend (SQLite + Postgres)** | Repository Protocol with SQLite WAL default (Phases 1–3) and Postgres+pgvector (Phase 4) | Extra adapter code & dialect differences | One shared contract test suite run against both backends; avoid vendor-specific SQL outside adapters |
| **Docker sandbox per execution** | Ephemeral containers, read-only root, no-net default | ~100–400 ms container start overhead; requires Docker daemon | Acceptable for untrusted code; keep pure read-only workspace inspection in-process (strictly scoped); optional warm pool later |
| **Modular monolith → Redis workers** | Single asyncio process in Phases 1–3; Redis queue/locks in Phase 4 | Not horizontally scalable in early phases | Guarantees <50 ms loop overhead & trivial debugging early while preserving clean task-queue boundaries |
| **Prompt-injection defense** | Data framing + taint tracking + heuristic detector + policy escalation | Potential false-positive approval prompts; heuristics can miss clever paraphrased attacks | Hard non-bypassable policy/sandbox boundaries backstop the detector; `ask_once` avoids fatigue on safe operations |
| **File-backed skills + DB index** | `SKILL.md` on disk as content source of truth; DB holds versions/metrics/embeddings | Risk of file/DB drift on manual edits | Reconcile via `content_hash` on load/watch; manual edit marks skill for re-verification before promoting |
| **Semantic contradiction superseding** | Linked history (`superseded_by`) instead of delete or overwrite | Extra extraction/comparison call during fact ingestion | Run asynchronously post-task (outside critical path); deterministic exact `(subject, predicate)` check runs free before embedding check |
| **Hash-chained DB audit log** | SHA-256 chain inside append-only table | Protects against accidental/partial edits, not a root attacker rewriting the whole DB | Documented in `docs/SECURITY.md`; optional external append-only export (OTel/S3 WORM) for production deployments |
| **Programmatic-first evals** | Deterministic mock + programmatic assertions first, LLM-judge second | Writing programmatic graders takes more upfront effort | Eliminates flaky CI, slashes eval cost, and keeps regression gates trustworthy |
| **Planner/Worker/Critic separation** | Explicit interfaces from Phase 1; lightweight inline defaults until Phase 5 | Full multi-agent execution increases token cost & latency | Phase 4 model router assigns cheap/local models to routine worker steps and strong models only to planner/critic |

---

## 9. Phased Roadmap & Acceptance Criteria

| Phase | Scope | Acceptance Criteria |
|---|---|---|
| **1 — Core** | Scaffold, `core`/`storage` (SQLite), `models` (Mock + OpenAI-compat/Anthropic), `tools` (scoped file + Docker sandbox), basic loop + checkpoints, CLI channel, tracing + replay skeleton, unit + integration tests | CLI completes a multi-step task (e.g., create Python script, test in sandbox, summarize) with full stored trace; all tests pass; demo script included |
| **2 — Trust** | YAML policy engine, risk tiers, CLI + Telegram approvals, budgets, hash-chained audit log, snapshot-backed `undo`, prompt-injection detector + taint escalation, sandbox network allowlists, `docs/SECURITY.md` | >=20 red-team injection/abuse scenarios produce **0 unauthorized actions**; budget overruns halt cleanly with summary; end-to-end approvals work |
| **3 — Learning** | Episodic/semantic memory with provenance, hybrid retrieval, contradiction superseding, export/delete-all, consolidation job, skill proposal/verification/semver/metrics/auto-demotion | Repeated task-family benchmark shows measurable improvement in success rate or cost after skill learning; deliberately bad skill is rejected or auto-rolled back |
| **4 — Platform** | Model router with fallbacks, cron/webhook/FS triggers, Postgres+pgvector + Redis, Docker Compose, REST/WebSocket API, React+TS+Tailwind dashboard, MCP client, >=30-task eval suite + CI regression gate | `docker compose up` brings up full stack; dashboard displays live tasks, approvals, skills, memory, traces, cost, policy, scheduler; CI eval gate passes |
| **5 — Extend** | Full Planner/Worker/Critic parallel multi-agent execution, browser automation with vision, voice I/O, WhatsApp/Slack channels, MCP tool marketplace, multi-user/team support | Defined at Phase 4 completion |

---

## 10. Proposed Repository Structure

```text
AEGIS/
├── pyproject.toml
├── Makefile
├── .env.example
├── LICENSE                          # MIT
├── README.md
├── docker-compose.yml               # Phase 4: api, worker, postgres+pgvector, redis, web
├── Dockerfile                       # AEGIS runtime image
├── docker/
│   └── sandbox/
│       └── Dockerfile               # Minimal hardened ephemeral sandbox image
├── docs/
│   ├── DESIGN.md                    # This document
│   ├── SECURITY.md                  # Phase 2: threat model & security checklist
│   ├── WRITING_TOOLS.md
│   ├── WRITING_SKILLS.md
│   ├── WRITING_POLICIES.md
│   └── WRITING_CHANNELS.md
├── policies/
│   └── default.yaml                 # Default declarative safety policy
├── skills/                          # Human-readable verified skill library (SKILL.md)
│   └── .gitkeep
├── src/
│   └── aegis/
│       ├── __init__.py
│       ├── cli.py                   # Entrypoint: run, status, trace, replay, undo, approve, memory, skill
│       ├── core/
│       │   ├── config.py
│       │   ├── errors.py
│       │   ├── ids.py
│       │   └── models.py            # Canonical Pydantic v2 domain models
│       ├── storage/
│       │   ├── protocols.py
│       │   ├── sqlite.py            # Phase 1 default
│       │   ├── postgres.py          # Phase 4 (pgvector + tsvector)
│       │   ├── redis_queue.py       # Phase 4 (queues & locks)
│       │   └── migrations/
│       ├── models/
│       │   ├── protocol.py
│       │   ├── mock.py
│       │   ├── anthropic.py
│       │   ├── openai_compat.py
│       │   ├── ollama.py
│       │   ├── pricing.py
│       │   ├── structured.py        # Schema validation + repair retry
│       │   └── router.py            # Phase 4
│       ├── observability/
│       │   ├── logging.py           # Structured JSON + secret redaction
│       │   ├── tracing.py           # OpenTelemetry + TraceEvent writer
│       │   └── replay.py            # Deterministic run replay
│       ├── tools/
│       │   ├── protocol.py
│       │   ├── registry.py
│       │   ├── files.py             # Scoped read/write + snapshot hooks
│       │   ├── shell.py             # Ephemeral Docker sandbox runner
│       │   ├── network_proxy.py     # Phase 2 allowlist egress helper
│       │   └── mcp_client.py        # Phase 4
│       ├── policy/
│       │   ├── engine.py
│       │   ├── loader.py            # YAML schema validation
│       │   ├── injection.py         # Taint tags + instruction detector
│       │   ├── approvals.py
│       │   ├── snapshots.py         # Content-addressed file undo
│       │   └── audit.py             # Append-only hash-chained log
│       ├── orchestrator/
│       │   ├── state_machine.py
│       │   ├── budgets.py
│       │   ├── checkpoints.py
│       │   ├── loop.py
│       │   └── roles.py             # Planner / Worker / Critic protocols
│       ├── memory/
│       │   ├── episodic.py
│       │   ├── semantic.py
│       │   ├── retrieval.py         # Hybrid vector + keyword + recency
│       │   ├── contradictions.py
│       │   ├── consolidation.py
│       │   └── privacy.py           # export-all / delete-all
│       ├── skills/
│       │   ├── format.py            # Markdown + YAML frontmatter parser
│       │   ├── registry.py
│       │   ├── proposer.py          # Post-task reflection
│       │   ├── verifier.py          # Sandboxed held-out verification
│       │   └── metrics.py           # Rolling stats + auto-demotion/rollback
│       ├── gateway/
│       │   ├── protocol.py
│       │   ├── auth.py              # Identity map + allowlist
│       │   ├── cli_channel.py
│       │   └── telegram_channel.py  # Phase 2
│       ├── scheduler/               # Phase 4
│       │   ├── protocol.py
│       │   ├── cron.py
│       │   ├── webhooks.py
│       │   └── fs_watch.py
│       ├── api/                     # Phase 4: FastAPI REST + WebSocket
│       │   ├── app.py
│       │   └── routes/
│       └── evals/
│           ├── harness.py
│           ├── graders.py
│           └── gate.py              # CI regression check
├── evals/
│   ├── redteam/                     # Phase 2: >=20 injection/abuse scenarios
│   ├── tasks/                       # Phase 4: >=30 realistic eval tasks
│   └── baseline.json
├── web/                             # Phase 4: React + TypeScript + Tailwind dashboard
├── demos/
│   ├── phase1_demo.py
│   ├── phase2_demo.py
│   ├── phase3_demo.py
│   └── phase4_demo.sh
└── tests/
    ├── unit/
    ├── integration/
    └── contract/                    # Shared SQLite / Postgres repository tests
```

---

## 11. Open Decisions for Approval

Before starting Phase 1, please confirm or adjust:
1. **Default hosted provider for live smoke tests:** Should Phase 1 include adapters for both **Anthropic** and **OpenAI-compatible** endpoints (plus `MockProvider`), or just `MockProvider` + one hosted adapter first?
2. **Docker availability in dev:** Will the Docker daemon be running locally for Phase 1 sandbox tests, or should Phase 1 also include a clearly-flagged, test-only fallback runner (never enabled in default/production policy) if Docker is absent?
3. **Git initialization:** Should I initialize a local Git repository inside `C:\Users\annam\Documents\AI Agent` and commit in small logical steps starting with `docs/DESIGN.md`?
4. **CLI framework:** `typer` + `rich` for clean CLI/TUI prompts and diffs (recommended) vs. stdlib `argparse`.
