# AEGIS

**AEGIS** is an open-source, self-improving autonomous AI agent platform built around three differentiators: **Trust**, **Verified Learning**, and **Observability**.

- **Design Document:** [docs/DESIGN.md](docs/DESIGN.md)
- **License:** MIT
- **Status:** All 5 phases complete (Core · Trust · Learning · Platform · Extend)

## Quickstart

### 1. Install
```bash
uv sync --extra dev
```

### 2. Configure environment
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

AEGIS defaults to **OpenRouter free models** (`AEGIS_OPENROUTER_MODEL=openrouter/free`), which automatically routes to an available free model supporting tool calling. Set `OPENROUTER_API_KEY` in `.env` (free key at https://openrouter.ai/keys).

For local development without Docker installed, set:
```env
AEGIS_SANDBOX_BACKEND=local_dev
```
For production/untrusted code, build and use the hardened Docker sandbox:
```bash
make sandbox-build
AEGIS_SANDBOX_BACKEND=docker
```

### 3. Run the Phase 1 demo
```bash
# Offline deterministic demo (MockProvider + full trace + replay)
uv run python demos/phase1_demo.py

# Live demo via OpenRouter free models (requires OPENROUTER_API_KEY)
uv run python demos/phase1_demo.py --live
```

### 4. CLI commands
```bash
uv run aegis doctor
uv run aegis run "Create a Python script that computes the first 10 Fibonacci numbers, run it, and summarize the output."
uv run aegis run --dry-run "Refactor stats.py"
uv run aegis status
uv run aegis replay <TASK_ID>
uv run aegis resume <TASK_ID>
```

### 5. Run tests & checks
```bash
uv run pytest
uv run ruff check src tests demos
uv run mypy src/aegis
```

## Roadmap
- **Phase 1 (Core):** Scaffold, model abstraction (OpenRouter free + OpenAI-compat + Mock), tool registry, scoped file tools, sandbox runner, agent loop + checkpoints, CLI channel, SQLite persistence, OTel tracing + replay, tests.
- **Phase 2 (Trust):** YAML policy engine, risk tiers, CLI & Telegram approvals, budgets, hash-chained audit log, snapshot-backed undo, prompt-injection detector, network allowlists, red-team suite (>=20 scenarios).
- **Phase 3 (Learning):** Episodic/semantic memory with provenance & contradiction handling, verified skill lifecycle (propose -> sandbox verify -> semver -> auto-rollback), consolidation job.
- **Phase 4 (Platform):** Model router with fallbacks, cron/webhook/FS triggers, Postgres+pgvector + Redis, Docker Compose, REST/WebSocket API, React dashboard, >=30-task eval suite in CI.
- **Phase 5 (Extend):** Parallel multi-agent Planner/Worker/Critic, browser automation with vision, voice I/O, WhatsApp/Slack, MCP marketplace, multi-user/team support.
