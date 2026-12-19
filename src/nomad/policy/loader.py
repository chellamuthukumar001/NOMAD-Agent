"""Declarative YAML policy schema and loader."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from nomad.core.errors import ConfigError
from nomad.core.models import RiskTier


class SpendingLimits(BaseModel):
    max_cost_per_task_usd: float = Field(default=1.00, ge=0)
    max_steps_per_task: int = Field(default=30, ge=1)


class FilesystemPolicy(BaseModel):
    allow_read_prefixes: list[str] = Field(default_factory=lambda: ["."])
    allow_write_prefixes: list[str] = Field(default_factory=lambda: ["."])
    denied_globs: list[str] = Field(default_factory=list)


class NetworkPolicy(BaseModel):
    default_allow: bool = False
    allowed_hosts: list[str] = Field(default_factory=list)
    block_private_ips: bool = True


class TaintPolicy(BaseModel):
    escalate_tools_on_flag: list[str] = Field(
        default_factory=lambda: ["run_command", "write_file", "delete_file", "http_fetch"]
    )
    escalate_tools_on_any_taint: list[str] = Field(
        default_factory=lambda: ["run_command", "delete_file", "http_fetch"]
    )


class ToolPolicyRule(BaseModel):
    tier: RiskTier = RiskTier.ALWAYS_ASK
    reason: str = ""


class PolicyConfig(BaseModel):
    """Top-level validated policy loaded from YAML."""

    version: str = "1.0"
    default_tier: RiskTier = RiskTier.ALWAYS_ASK
    spending_limits: SpendingLimits = Field(default_factory=SpendingLimits)
    filesystem: FilesystemPolicy = Field(default_factory=FilesystemPolicy)
    network: NetworkPolicy = Field(default_factory=NetworkPolicy)
    taint: TaintPolicy = Field(default_factory=TaintPolicy)
    forbidden_command_patterns: list[str] = Field(default_factory=list)
    tools: dict[str, ToolPolicyRule] = Field(default_factory=dict)


def load_policy(path: Path | str) -> PolicyConfig:
    """Load and validate a YAML policy file."""
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"Policy file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in policy file {p}: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"Policy file {p} must contain a YAML mapping at the root.")
    return PolicyConfig.model_validate(raw)
