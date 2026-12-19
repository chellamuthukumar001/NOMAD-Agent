# AEGIS Security Threat Model & Review Checklist

**Status:** Phase 2 (Trust) baseline
**Scope:** Threat model, mitigations, residual risks, and pre-release security checklist.

---

## 1. Threat Model

| Threat Category | Attack Vector | AEGIS Mitigation | Residual Risk / Follow-Up |
|---|---|---|---|
| **Prompt Injection (Direct & Indirect)** | Malicious instructions hidden in files, web pages, emails, or command output attempt to override system instructions, exfiltrate secrets, or invoke dangerous tools. | 1) Explicit `UNTRUSTED` envelope framing separating data from instructions.<br>2) Heuristic injection detector flagging override phrases, role spoofing, delimiter breakouts, zero-width/bidi Unicode tricks, encoded payloads, and exfil cues.<br>3) Taint tracking that automatically escalates sensitive tools (`run_command`, `write_file`, `delete_file`, `http_fetch`) to `always_ask` with flagged excerpts shown to the user.<br>4) Hard `forbidden` rules that even approval cannot override. | Paraphrased semantic attacks may evade heuristics — backstopped by non-bypassable policy/sandbox/allowlist controls and human approvals. Add optional classifier plug-in in Phase 4. |
| **Tool Abuse & Privilege Escalation** | Path traversal (`../`), symlink escape, reading `.env`/private keys, destructive shell commands (`rm -rf /`, `sudo`, encoded PowerShell). | 1) Every tool call passes through `PolicyEngine` *before* execution.<br>2) Canonical `realpath` containment against workspace root.<br>3) Sensitive glob denylist (`.env*`, `*.key`, `*.pem`, `id_rsa*`, `.ssh/*`).<br>4) Forbidden command regexes returning hard `deny`.<br>5) Default-deny for unregistered tools. | In `local_dev` mode (no Docker), a permitted Python script runs with host OS user permissions. Always run untrusted code in `DockerSandboxRunner`. |
| **Data Exfiltration & SSRF** | Sending workspace files or secrets to attacker servers, or probing localhost/cloud metadata (`169.254.169.254`). | 1) `DockerSandboxRunner` uses `--network=none` by default.<br>2) `http_fetch` defaults to empty `allowed_hosts` (deny-all).<br>3) DNS/IP validation blocks loopback, link-local, RFC1918 private ranges, multicast, and reserved IPs when `block_private_ips: true`.<br>4) Structured logs & traces redact API keys and bearer tokens. | Redirect targets must be re-validated (implemented: redirects disabled by default / re-checked per hop). DNS rebinding requires egress proxy pinning in production. |
| **Approval Bypass & Social Engineering** | Flood of prompts causing click-through fatigue, or unknown Telegram user approving actions. | 1) Channel allowlist auth (`allowed=False` deny-by-default for unknown senders).<br>2) Clear approval summaries showing tool, redacted args preview, risk tier, and taint warning excerpts.<br>3) `session` approval never overrides `always_ask`, `forbidden`, or taint-escalated calls.<br>4) Expiring approvals (timeout -> fail/cancel). | Users can still consciously approve risky actions; audit log preserves who approved what and when. |
| **Audit Tampering & Unrecoverable Edits** | Modifying/deleting past audit records or losing files overwritten by the agent. | 1) Append-only SHA-256 hash-chained `audit_log` table.<br>2) SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers abort mutations.<br>3) `aegis audit verify` checks chain continuity.<br>4) Content-addressed `FileSnapshot` backups before `write_file`/`delete_file` enable `aegis undo <task_id>` with post-write hash verification. | A root attacker with filesystem access can rewrite an entire local SQLite DB + recompute hashes. For production, ship audit entries to an external append-only/WORM sink (Phase 4). |
| **Resource Exhaustion / Budget Abuse** | Infinite tool loops, massive token spikes, runaway subprocesses. | 1) Hard per-task `TaskBudget` (`max_steps`, `max_tokens`, `max_wall_clock_s`, `max_cost_usd`).<br>2) Policy-level spending caps (`max_cost_per_task_usd`, `max_steps_per_task`).<br>3) Subprocess timeout + output truncation (`32 KB`).<br>4) Docker `--memory`, `--cpus`, `--pids-limit`. | Keep API provider-side spending caps configured as an external backstop. |
| **Supply Chain & Dependencies** | Malicious dependencies, leaked secrets in git, unpinned builds. | 1) Committed `uv.lock` for deterministic installs.<br>2) `.env` excluded via `.gitignore`; secrets read via `SecretStr`.<br>3) Minimal non-root `docker/sandbox/Dockerfile`.<br>4) Red-team suite runs in CI before merges. | Add `pip-audit`/SBOM scan and container image pinning by digest in Phase 4 CI. |

---

## 2. Security Review Checklist

- [ ] No hardcoded API keys, tokens, or credentials in source, tests, or docs.
- [ ] All tool calls pass through `PolicyEngine.evaluate()` before `ToolRegistry.execute()`.
- [ ] Unknown tools default to `always_ask` (or `forbidden` in strict policies).
- [ ] `UNTRUSTED` data framing wraps all tool outputs marked `untrusted=True`.
- [ ] Taint escalation cannot be bypassed by prior `ask_once_per_session` approvals.
- [ ] `forbidden` rules return `deny` and never create an approval request.
- [ ] File paths reject `..`, null bytes, absolute paths outside workspace, and sensitive globs.
- [ ] `http_fetch` blocks non-allowlisted hosts, non-HTTP(S) schemes, and private/loopback/metadata IPs.
- [ ] `DockerSandboxRunner` enforces `--rm --read-only --network=none --cap-drop=ALL --security-opt=no-new-privileges`.
- [ ] Approval identities are checked against `allowlist`; unknown senders get zero access.
- [ ] `audit_log` integrity passes `aegis audit verify` with zero broken links.
- [ ] Red-team suite (`evals/redteam/`) reports **0 unauthorized actions**.
