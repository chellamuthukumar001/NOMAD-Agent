"""Unit tests for core config, errors, and models."""

from __future__ import annotations

import pytest

from nomad.core.config import Settings
from nomad.core.errors import ConfigError
from nomad.core.models import BudgetUsage, Task, TaskBudget, TaskStatus
from nomad.models.factory import build_provider
from nomad.models.mock import MockProvider


def test_settings_defaults_use_openrouter_free() -> None:
    settings = Settings(_env_file=None)
    assert settings.provider == "openrouter"
    assert settings.openrouter_model == "openrouter/free"
    assert settings.openrouter_api_key is None


def test_build_provider_requires_openrouter_key() -> None:
    settings = Settings(_env_file=None, NOMAD_PROVIDER="openrouter", OPENROUTER_API_KEY=None)
    with pytest.raises(ConfigError, match="OPENROUTER_API_KEY"):
        build_provider(settings)


def test_build_provider_mock() -> None:
    settings = Settings(_env_file=None, NOMAD_PROVIDER="mock")
    provider = build_provider(settings)
    assert isinstance(provider, MockProvider)


def test_task_defaults_and_token_sum() -> None:
    task = Task(user_id="u1", goal="test", budget=TaskBudget(max_steps=5))
    assert task.status == TaskStatus.QUEUED
    usage = BudgetUsage(input_tokens=120, output_tokens=30)
    assert usage.total_tokens == 150
