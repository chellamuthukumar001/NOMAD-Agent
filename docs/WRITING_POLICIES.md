# Writing NOMAD Policies

Policies live in declarative YAML (default: `policies/default.yaml`) and are validated by `PolicyConfig` in `src/nomad/policy/loader.py`.

## Key Sections
- `default_tier`: Fallback for unregistered tools (`always_ask` or `forbidden`).
- `spending_limits`: Global `max_cost_per_task_usd` and `max_steps_per_task`.
- `filesystem`: Allowed read/write prefixes (workspace-relative) and `denied_globs` (`.env*`, `*.key`, `id_rsa*`, etc.).
- `network`: `default_allow: false`, domain `allowed_hosts` (supports `*.example.com`), and `block_private_ips: true`.
- `taint`: Lists tools automatically escalated to `always_ask` when untrusted data is flagged (or present).
- `forbidden_command_patterns`: Regex denylist returning hard `deny` for `run_command`.
- `tools`: Per-tool `tier` (`auto_allow`, `ask_once_per_session`, `always_ask`, `forbidden`) and `reason`.

Validate policy edits via API (`PUT /api/policy`) or `uv run pytest tests/unit/test_policy_and_trust.py`.
