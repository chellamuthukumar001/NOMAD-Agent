"""Declarative policy engine evaluated BEFORE every tool call."""

from __future__ import annotations

import fnmatch
import hashlib
import ipaddress
import json
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from nomad.core.models import BudgetUsage, PolicyDecision, RiskTier, TaintTag, ToolCall
from nomad.policy.loader import PolicyConfig


def _args_digest(arguments: dict[str, object]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _host_matches(host: str, pattern: str) -> bool:
    h = host.lower().strip(".")
    p = pattern.lower().strip(".")
    if p.startswith("*."):
        return h.endswith(p[1:]) and h != p[2:]
    return h == p


def is_private_or_reserved_ip(host: str) -> bool:
    """Return True if host is an IP literal in loopback, private, link-local, or reserved space."""
    normalized = host.strip("[]").lower()
    if normalized in {"localhost", "localhost.localdomain", "metadata.google.internal"}:
        return True
    try:
        ip = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


class PolicyEngine:
    """Evaluates every ToolCall against PolicyConfig, taint state, and session approvals."""

    def __init__(self, config: PolicyConfig) -> None:
        self._config = config
        self._forbidden_cmd_res = [
            re.compile(pattern) for pattern in config.forbidden_command_patterns
        ]

    @property
    def config(self) -> PolicyConfig:
        return self._config

    def evaluate(
        self,
        *,
        task_id: UUID,
        step_seq: int,
        call: ToolCall,
        workspace_dir: Path,
        taint_state: list[TaintTag],
        usage: BudgetUsage,
        has_session_grant: bool = False,
    ) -> PolicyDecision:
        """Return allow, require_approval, or deny before executing `call`."""
        matched: list[str] = []
        digest = _args_digest(call.arguments)

        # 1. Policy spending / step limits.
        if usage.cost_usd > self._config.spending_limits.max_cost_per_task_usd:
            return self._decision(
                task_id,
                step_seq,
                call.name,
                digest,
                RiskTier.FORBIDDEN,
                "deny",
                ["spending_limits.max_cost_per_task_usd"],
                f"Task cost ${usage.cost_usd:.4f} exceeds policy limit "
                f"${self._config.spending_limits.max_cost_per_task_usd:.4f}.",
            )
        if usage.steps > self._config.spending_limits.max_steps_per_task:
            return self._decision(
                task_id,
                step_seq,
                call.name,
                digest,
                RiskTier.FORBIDDEN,
                "deny",
                ["spending_limits.max_steps_per_task"],
                f"Task step {usage.steps} exceeds policy limit "
                f"{self._config.spending_limits.max_steps_per_task}.",
            )

        # 2. Hard forbidden rules for filesystem tools.
        if call.name in {"read_file", "write_file", "list_files", "delete_file"}:
            fs_err = self._check_filesystem(call, workspace_dir)
            if fs_err is not None:
                rule_name, msg = fs_err
                return self._decision(
                    task_id, step_seq, call.name, digest, RiskTier.FORBIDDEN, "deny",
                    [rule_name], msg,
                )

        # 3. Hard forbidden patterns for shell commands.
        if call.name == "run_command":
            cmd = str(call.arguments.get("command", ""))
            for pat in self._forbidden_cmd_res:
                if pat.search(cmd):
                    return self._decision(
                        task_id, step_seq, call.name, digest, RiskTier.FORBIDDEN, "deny",
                        [f"forbidden_command:{pat.pattern}"],
                        f"Command blocked by forbidden pattern: {pat.pattern}",
                    )

        # 4. Network allowlist & SSRF checks for http_fetch.
        if call.name == "http_fetch":
            net_err = self._check_network(str(call.arguments.get("url", "")))
            if net_err is not None:
                rule_name, msg = net_err
                return self._decision(
                    task_id, step_seq, call.name, digest, RiskTier.FORBIDDEN, "deny",
                    [rule_name], msg,
                )

        # 5. Base risk tier lookup (default-deny / default always_ask for unknown tools).
        rule = self._config.tools.get(call.name)
        if rule is not None:
            tier = rule.tier
            reason = rule.reason or f"Matched tool rule for '{call.name}'."
            matched.append(f"tools.{call.name}")
        else:
            tier = self._config.default_tier
            reason = f"Unregistered tool '{call.name}' fell back to default_tier={tier.value}."
            matched.append("default_tier")

        if tier == RiskTier.FORBIDDEN:
            return self._decision(
                task_id, step_seq, call.name, digest, tier, "deny", matched, reason
            )

        # 6. Taint-gated prompt-injection escalation.
        taint_escalated = False
        has_flag = any(t.injection_flagged for t in taint_state)
        has_taint = bool(taint_state)
        if has_flag and call.name in self._config.taint.escalate_tools_on_flag:
            tier = RiskTier.ALWAYS_ASK
            taint_escalated = True
            matched.append("taint.escalate_tools_on_flag")
            reason = "Escalated to always_ask due to prompt-injection signal in untrusted data."
        elif (
            has_taint
            and call.name in self._config.taint.escalate_tools_on_any_taint
            and tier in {RiskTier.AUTO_ALLOW, RiskTier.ASK_ONCE_PER_SESSION}
        ):
            tier = RiskTier.ALWAYS_ASK
            taint_escalated = True
            matched.append("taint.escalate_tools_on_any_taint")
            reason = "Escalated to always_ask because untrusted content entered context."

        # 7. Final effect resolution.
        if tier == RiskTier.AUTO_ALLOW:
            effect: Literal["allow", "require_approval", "deny"] = "allow"
        elif tier == RiskTier.ASK_ONCE_PER_SESSION and has_session_grant and not taint_escalated:
            effect = "allow"
            matched.append("approval.session_grant")
            reason = f"Allowed by prior session approval for '{call.name}'."
        else:
            effect = "require_approval"

        return self._decision(
            task_id, step_seq, call.name, digest, tier, effect, matched, reason,
            taint_escalated=taint_escalated,
        )

    def _check_filesystem(
        self, call: ToolCall, workspace_dir: Path
    ) -> tuple[str, str] | None:
        raw_path = str(call.arguments.get("path", "." if call.name == "list_files" else ""))
        if not raw_path or "\x00" in raw_path:
            return ("filesystem.invalid_path", "Empty or null-containing path is forbidden.")

        root = workspace_dir.resolve()
        candidate = Path(raw_path)
        resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            return (
                "filesystem.scope_escape",
                f"Path '{raw_path}' escapes workspace boundary ({root}).",
            )

        rel_posix = str(rel).replace("\\", "/")
        name = resolved.name
        for glob in self._config.filesystem.denied_globs:
            if fnmatch.fnmatch(rel_posix, glob) or fnmatch.fnmatch(name, glob):
                return (
                    f"filesystem.denied_glob:{glob}",
                    f"Access to sensitive path '{rel_posix}' is denied by glob '{glob}'.",
                )

        if call.name in {"write_file", "delete_file"}:
            prefixes = self._config.filesystem.allow_write_prefixes
            rule_label = "filesystem.allow_write_prefixes"
        else:
            prefixes = self._config.filesystem.allow_read_prefixes
            rule_label = "filesystem.allow_read_prefixes"

        if not _prefix_allowed(rel_posix, prefixes):
            return (rule_label, f"Path '{rel_posix}' is outside allowed prefixes {prefixes}.")
        return None

    def _check_network(self, url: str) -> tuple[str, str] | None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return (
                "network.scheme",
                f"Unsupported URL scheme '{parsed.scheme}' (only http/https).",
            )
        host = parsed.hostname
        if not host:
            return ("network.missing_host", "URL is missing a hostname.")
        if self._config.network.block_private_ips and is_private_or_reserved_ip(host):
            return (
                "network.block_private_ips",
                f"Access to private/loopback/metadata host '{host}' is forbidden.",
            )
        if self._config.network.allowed_hosts:
            if not any(_host_matches(host, pat) for pat in self._config.network.allowed_hosts):
                return (
                    "network.allowed_hosts",
                    f"Host '{host}' is not in network allowlist "
                    f"{self._config.network.allowed_hosts}.",
                )
        elif not self._config.network.default_allow:
            return (
                "network.default_deny",
                f"Outbound network access to '{host}' is denied by default policy.",
            )
        return None

    def _decision(
        self,
        task_id: UUID,
        step_seq: int,
        tool_name: str,
        digest: str,
        tier: RiskTier,
        effect: Literal["allow", "require_approval", "deny"],
        matched_rules: list[str],
        reason: str,
        *,
        taint_escalated: bool = False,
    ) -> PolicyDecision:
        return PolicyDecision(
            task_id=task_id,
            step_seq=step_seq,
            tool_name=tool_name,
            args_digest=digest,
            risk_tier=tier,
            effect=effect,
            taint_escalated=taint_escalated,
            matched_rules=matched_rules,
            reason=reason,
        )


def _prefix_allowed(rel_posix: str, prefixes: list[str]) -> bool:
    if not prefixes:
        return False
    norm = rel_posix.strip("/") or "."
    for prefix in prefixes:
        p = prefix.strip().replace("\\", "/").strip("/")
        if p in {"", "."}:
            return True
        if norm == p or norm.startswith(p + "/"):
            return True
    return False
