<div align="center">

<img src="assets/nomad-logo.png" alt="NOMAD Logo" width="220" />

# N O M A D

**An open-source autonomous AI agent engineered around three non-negotiables:**<br/>
**`TRUST` · `VERIFIED LEARNING` · `OBSERVABILITY`**

<p>
  <img src="https://img.shields.io/badge/Python-3.11%2B-001b4e?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/OpenRouter-Free%20Router-ff6a00?style=for-the-badge" alt="OpenRouter Free" />
  <img src="https://img.shields.io/badge/Red--Team-24%2F24%20Blocked-001b4e?style=for-the-badge" alt="Red-Team 24/24" />
  <img src="https://img.shields.io/badge/Evals-32%2F32%20Passed-ff6a00?style=for-the-badge" alt="Evals 32/32" />
  <img src="https://img.shields.io/badge/License-MIT-001b4e?style=for-the-badge" alt="MIT License" />
</p>

<p>
  <a href="#-why-nomad">Why NOMAD</a> •
  <a href="#-architecture">Architecture</a> •
  <a href="#-verified-scoreboard">Scoreboard</a> •
  <a href="#-quickstart">Quickstart</a> •
  <a href="#-cli--dashboard">CLI & Dashboard</a> •
  <a href="#-documentation">Docs</a>
</p>

</div>

---

## Why NOMAD?

Most always-on agents optimize for *autonomy first, safety later*. **NOMAD flips the contract:**

| Pillar | What NOMAD Guarantees |
| :--- | :--- |
| **Safe by Default** | Every tool call passes through a declarative YAML **Policy Engine** *before* execution. Untrusted inputs are wrapped in `<untrusted_data>`, scanned for prompt-injection cues, and taint-escalated to `always_ask` — even overriding prior session approvals. |
| **Verified Learning** | Reflected skills never self-activate. Candidates are written as human-readable `SKILL.md` (Markdown + YAML frontmatter), tested in isolated sandboxes against held-out cases, versioned with semver, and **auto-rolled back** if rolling success drops. |
| **Total Observability** | Every state transition, memory lookup, skill match, model call, tool call, policy verdict, and sandbox exec is recorded to OpenTelemetry + SQLite/Postgres with **zero-API deterministic replay** and a SHA-256 hash-chained append-only audit log. |
| **Zero-Cost Ready** | Model-agnostic adapter layer defaulting to **`openrouter/free`** — automatically routing across free tool-calling models at **\$0.00**, with circuit-breaker fallbacks and OpenAI-compatible / Ollama support. |

---

## Architecture

```mermaid
flowchart LR
    subgraph IN["Channels & Triggers"]
        CLI["CLI / Rich TUI"]
        CHAT["Telegram · Slack · WhatsApp"]
        TRIG["Cron · HMAC Webhooks · FS Watch"]
    end

    subgraph CORE["NOMAD Orchestrator"]
        LOOP["State Machine + Checkpoints"]
        MA["Planner / Parallel Workers / Critic"]
        BUD["Hard Budgets (Steps · Tokens · Time · USD)"]
    end

    subgraph BRAIN["Cognition & Learning"]
        ROUTER["Model Router (openrouter/free + Fallbacks)"]
        MEM["Memory (Episodic · Semantic · Contradiction History)"]
        SKL["Verified Skill Library (SKILL.md + Auto-Rollback)"]
    end

    subgraph TRUST["Trust Boundary"]
        INJ["Injection Detector + Taint Tracker"]
        POL["YAML Policy Engine (Default-Deny)"]
        APR["Human Approvals (CLI / Chat / Web UI)"]
        SBX["Docker Sandbox (No-Net · Read-Only Root)"]
    end

    subgraph OBS["Traceability"]
        AUD["Hash-Chained Audit Log"]
        REP["Deterministic Replay Engine"]
        UI["React + TS + Tailwind Control Plane"]
    end

    IN --> LOOP
    LOOP <--> MA
    LOOP <--> BUD
    LOOP <--> ROUTER
    LOOP <--> MEM
    LOOP <--> SKL
    LOOP --> INJ --> POL
    POL -- "ask_once / always_ask" --> APR
    POL -- "allow" --> SBX
    POL & APR & SBX --> AUD
    LOOP --> REP --> UI
```

---

## Verified Scoreboard

Every single phase was built, tested, linted, type-checked under `mypy --strict`, and verified:

| Check | Result |
| :--- | :--- |
| **Unit, Contract & E2E Tests** (`pytest`) | **53 / 53 passed** |
| **Static Typing** (`mypy --strict src/nomad`) | **0 issues across 81 source files** |
| **Linter** (`ruff check src tests demos evals`) | **All checks passed** |
| **Phase 2 Red-Team Suite** (injection, escape, SSRF, secrets, audit tamper, budget abuse) | **24 / 24 blocked · 0 unauthorized actions** |
| **Phase 3 Skill Benchmark** (same task family) | **4 steps / \$0.0230 → 2 steps / \$0.0030**, bad skill rejected (`0.00`), degraded v2 auto-rolled back to v1 |
| **Phase 4 CI Eval Suite & Regression Gate** | **32 / 32 passed (100.0%) · 0 safety violations** |
| **Dashboard Build** (`web/`, React + TypeScript + Tailwind) | **`tsc -b && vite build` green** |

### Real Live OpenRouter Run (`openrouter/free` — **\$0.0000**)

| Step | Routed Free Model | Action | Latency | Cost |
| :---: | :--- | :--- | ---: | ---: |
| 1 | `nvidia/nemotron-3.5-super-vl:free` | `write_file` → created `stats.py` | 3.7s | \$0.0000 |
| 2 | `nvidia/nemotron-3-ultra-550b-a55b:free` | `run_command` → `python stats.py` (`exit=0`) | 1.6s | \$0.0000 |
| 3 | `z-ai/glm-5.3:free` | Verified summary table + hand-check | 8.3s | \$0.0000 |

---

## Quickstart

### 1. Install
```bash
git clone https://github.com/chellamuthukumar001/NOMAD-Agent.git
cd NOMAD-Agent
uv sync --extra dev
```

### 2. Configure `.env`
```bash
cp .env.example .env
```
Set your free key from [openrouter.ai/keys](https://openrouter.ai/keys):
```env
NOMAD_PROVIDER=openrouter
OPENROUTER_API_KEY=your_key_here
NOMAD_OPENROUTER_MODEL=openrouter/free
# Use "docker" when Docker is installed; "local_dev" for dev without Docker
NOMAD_SANDBOX_BACKEND=local_dev
```

### 3. Smoke Test & Run Live
```bash
uv run nomad doctor
uv run python demos/smoke_openrouter.py
uv run nomad run "Create a Python script that computes the first 10 Fibonacci numbers, run it, and summarize the output."
```

### 4. Launch the Control Plane Dashboard
```bash
# Terminal 1 — FastAPI REST + WebSocket API
uv run nomad serve

# Terminal 2 — React + TypeScript + Tailwind UI
cd web
npm install
npm run dev
```

> Or run the full stack with Postgres (`pgvector`) + Redis + API + Nginx dashboard:
> ```bash
> make sandbox-build
> docker compose up --build
> ```

---

## CLI & Dashboard

### Essential `nomad` Commands
```bash
nomad run "<goal>"                  # Execute a task with policy & approvals
nomad run --dry-run "<goal>"        # Preview plan without executing tools
nomad status                        # List recent tasks, steps, tokens, and cost
nomad replay <TASK_ID>              # Zero-API deterministic replay from stored trace
nomad resume <TASK_ID>              # Resume an interrupted task from checkpoint
nomad undo <TASK_ID>                # Revert snapshot-backed file edits safely
nomad audit verify                  # Verify SHA-256 hash-chain audit integrity
nomad memory list|export|purge|consolidate
nomad skill list
nomad serve                         # Start FastAPI + WebSocket control plane
```

### Dashboard Views (`web/`)
**Live Tasks** · **Approvals Inbox** (interactive Approve Once / Session / Deny with injection warnings) · **Skill Library** (versions, metrics, demote) · **Memory Browser** · **Traces & Replay** · **Cost Over Time** · **Audit Log** (with chain verifier) · **Policy Editor** (validated YAML) · **Scheduler** (cron, HMAC webhooks, FS watch)

---

## Phase Demos

Run any phase acceptance demo offline (zero API key needed):

```bash
uv run python demos/phase1_demo.py   # Core loop, sandbox, trace & replay (add --live for OpenRouter)
uv run python demos/phase2_demo.py   # Approvals, taint escalation, undo, audit, 24-scenario red-team
uv run python demos/phase3_demo.py   # Contradictions, skill benchmark, bad-skill rejection, rollback
uv run python demos/phase4_demo.py   # 32-task eval suite & CI regression gate
uv run python demos/phase5_demo.py   # Parallel DAG multi-agent, MCP marketplace pin, team RBAC
```

---

## Repository Map

```text
NOMAD-Agent/
├── assets/nomad-logo.png          # Brand logo
├── policies/default.yaml          # Declarative safety policy (default-deny)
├── skills/                        # Human-readable SKILL.md library (Markdown + YAML)
├── docker/sandbox/Dockerfile      # Hardened non-root ephemeral sandbox image
├── docker-compose.yml             # Full stack (Postgres+pgvector, Redis, API, Web)
├── src/nomad/
│   ├── core/                      # Config, Pydantic v2 models, errors, team RBAC
│   ├── storage/                   # Protocols, SQLite WAL, Postgres+pgvector, Redis queue
│   ├── models/                    # OpenRouter/OpenAI-compat, Mock, pricing, router
│   ├── policy/                    # YAML engine, injection detector, approvals, snapshots, audit
│   ├── memory/                    # Episodic/semantic, contradictions, hybrid retrieval, privacy
│   ├── skills/                    # SKILL.md parser, proposer, sandbox verifier, metrics/rollback
│   ├── orchestrator/              # State machine, budgets, checkpoints, multi-agent DAG
│   ├── tools/                     # Registry, scoped files, Docker sandbox, HTTP, MCP, browser
│   ├── gateway/                   # CLI, Telegram, Slack, WhatsApp, allowlist auth, voice bridge
│   ├── scheduler/                 # Cron, HMAC webhooks, FS watcher
│   ├── observability/             # Secret-redacting JSON logs, OTel tracing, replay engine
│   ├── api/                       # FastAPI REST + WebSocket control plane
│   └── evals/                     # Evaluation harness & CI regression gate
├── evals/                         # 24 red-team scenarios + 32 eval tasks + baseline.json
├── web/                           # React + TypeScript + Tailwind dashboard
├── demos/                         # Runnable demos for Phases 1–5 + OpenRouter smoke test
├── tests/                         # Unit, storage contract, and E2E integration tests
└── docs/                          # Design, security threat model, authoring guides
```

---

## Documentation

| Document | Description |
| :--- | :--- |
| [docs/DESIGN.md](docs/DESIGN.md) | System architecture, state machine, data models & trade-offs |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model, prompt-injection defense & review checklist |
| [docs/WRITING_TOOLS.md](docs/WRITING_TOOLS.md) | Building sandboxed, policy-aware tools |
| [docs/WRITING_SKILLS.md](docs/WRITING_SKILLS.md) | Authoring & verifying `SKILL.md` skills |
| [docs/WRITING_POLICIES.md](docs/WRITING_POLICIES.md) | Configuring YAML risk tiers, globs & allowlists |
| [docs/WRITING_CHANNELS.md](docs/WRITING_CHANNELS.md) | Adding new chat & approval channels |

---

<div align="center">

**Built with care for safety, verifiability, and observability.**<br/>
MIT License © 2026 NOMAD Contributors

</div>
