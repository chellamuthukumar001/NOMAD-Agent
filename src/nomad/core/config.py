"""Environment-backed configuration via Pydantic Settings.

Secrets are never hardcoded; load them from environment variables or a local `.env` file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for NOMAD."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Model provider ---
    provider: Literal["openrouter", "openai_compat", "mock"] = Field(
        default="openrouter", alias="NOMAD_PROVIDER"
    )
    openrouter_api_key: SecretStr | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(
        default="https://openrouter.ai/api/v1", alias="NOMAD_OPENROUTER_BASE_URL"
    )
    openrouter_model: str = Field(
        default="openrouter/free", alias="NOMAD_OPENROUTER_MODEL"
    )
    openrouter_site_url: str = Field(
        default="https://github.com/chellamuthukumar001/NOMAD-Agent",
        alias="NOMAD_OPENROUTER_SITE_URL",
    )
    openrouter_app_name: str = Field(default="NOMAD", alias="NOMAD_OPENROUTER_APP_NAME")
    openrouter_categories: str = Field(
        default="cli-agent,cloud-agent,programming-app",
        alias="NOMAD_OPENROUTER_CATEGORIES",
    )

    openai_compat_base_url: str = Field(
        default="http://localhost:11434/v1", alias="OPENAI_COMPAT_BASE_URL"
    )
    openai_compat_api_key: SecretStr | None = Field(
        default=None, alias="OPENAI_COMPAT_API_KEY"
    )
    openai_compat_model: str = Field(default="llama3.1", alias="OPENAI_COMPAT_MODEL")

    # --- Storage & workspace ---
    data_dir: Path = Field(default=Path(".nomad"), alias="NOMAD_DATA_DIR")
    db_path: Path = Field(default=Path(".nomad/nomad.db"), alias="NOMAD_DB_PATH")
    workspace_dir: Path = Field(
        default=Path(".nomad/workspace"), alias="NOMAD_WORKSPACE_DIR"
    )

    # --- Sandbox ---
    sandbox_backend: Literal["docker", "local_dev"] = Field(
        default="docker", alias="NOMAD_SANDBOX_BACKEND"
    )
    docker_sandbox_image: str = Field(
        default="nomad-sandbox:latest", alias="NOMAD_DOCKER_SANDBOX_IMAGE"
    )
    sandbox_memory_limit: str = Field(default="256m", alias="NOMAD_SANDBOX_MEMORY_LIMIT")
    sandbox_cpu_limit: float = Field(default=1.0, alias="NOMAD_SANDBOX_CPU_LIMIT")
    sandbox_timeout_s: float = Field(default=30.0, alias="NOMAD_SANDBOX_TIMEOUT_S")

    # --- Budgets ---
    default_max_steps: int = Field(default=25, ge=1, alias="NOMAD_DEFAULT_MAX_STEPS")
    default_max_tokens: int = Field(default=120_000, ge=1, alias="NOMAD_DEFAULT_MAX_TOKENS")
    default_max_wall_clock_s: float = Field(
        default=300.0, gt=0, alias="NOMAD_DEFAULT_MAX_WALL_CLOCK_S"
    )
    default_max_cost_usd: float = Field(
        default=1.00, ge=0, alias="NOMAD_DEFAULT_MAX_COST_USD"
    )

    # --- Observability ---
    log_level: str = Field(default="INFO", alias="NOMAD_LOG_LEVEL")
    log_json: bool = Field(default=True, alias="NOMAD_LOG_JSON")
    otel_enabled: bool = Field(default=True, alias="NOMAD_OTEL_ENABLED")
    otel_console_export: bool = Field(default=False, alias="NOMAD_OTEL_CONSOLE_EXPORT")

    # --- Policy & Trust (Phase 2) ---
    policy_path: Path = Field(default=Path("policies/default.yaml"), alias="NOMAD_POLICY_PATH")
    snapshot_dir: Path = Field(default=Path(".nomad/snapshots"), alias="NOMAD_SNAPSHOT_DIR")
    skills_dir: Path = Field(default=Path("skills"), alias="NOMAD_SKILLS_DIR")
    approval_timeout_s: float = Field(default=300.0, gt=0, alias="NOMAD_APPROVAL_TIMEOUT_S")

    # --- Telegram channel (Phase 2, optional) ---
    telegram_bot_token: SecretStr | None = Field(default=None, alias="TELEGRAM_BOT_TOKEN")
    telegram_allowed_user_ids: str = Field(default="", alias="TELEGRAM_ALLOWED_USER_IDS")

    # --- Identity ---
    default_user_id: str = Field(default="local-user", alias="NOMAD_DEFAULT_USER_ID")

    def ensure_dirs(self) -> None:
        """Create required runtime directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self.skills_dir.mkdir(parents=True, exist_ok=True)

    def parsed_telegram_allowlist(self) -> set[str]:
        """Return allowlisted Telegram numeric user IDs parsed from CSV env var."""
        return {
            item.strip() for item in self.telegram_allowed_user_ids.split(",") if item.strip()
        }
