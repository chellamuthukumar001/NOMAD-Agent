"""Unit tests for state machine, budgets, and secret redaction/observability."""

from __future__ import annotations

import pytest

from aegis.core.errors import BudgetExceededError, InvalidStateTransitionError
from aegis.core.models import TaskBudget, TaskStatus
from aegis.observability.logging import redact_data, redact_text
from aegis.orchestrator.budgets import BudgetEnforcer
from aegis.orchestrator.state_machine import can_transition, validate_transition


def test_state_machine_transitions() -> None:
    assert can_transition(TaskStatus.QUEUED, TaskStatus.PLANNING)
    assert can_transition(TaskStatus.RUNNING, TaskStatus.AWAITING_APPROVAL)
    assert can_transition(TaskStatus.AWAITING_APPROVAL, TaskStatus.RUNNING)
    assert can_transition(TaskStatus.VERIFYING, TaskStatus.DONE)
    assert not can_transition(TaskStatus.DONE, TaskStatus.RUNNING)
    assert not can_transition(TaskStatus.QUEUED, TaskStatus.DONE)

    with pytest.raises(InvalidStateTransitionError):
        validate_transition(TaskStatus.DONE, TaskStatus.PLANNING)


def test_budget_enforcer_triggers_on_steps_tokens_and_cost() -> None:
    b = BudgetEnforcer(TaskBudget(max_steps=2, max_tokens=100, max_cost_usd=0.05))
    b.record_step()
    b.check()
    b.record_step()
    b.check()
    b.record_step()
    with pytest.raises(BudgetExceededError) as exc_info:
        b.check()
    assert exc_info.value.dimension == "steps"

    b2 = BudgetEnforcer(TaskBudget(max_steps=10, max_tokens=50, max_cost_usd=1.0))
    b2.record_model_usage(40, 20, 0.0)
    with pytest.raises(BudgetExceededError) as exc_info2:
        b2.check()
    assert exc_info2.value.dimension == "tokens"

    b3 = BudgetEnforcer(TaskBudget(max_steps=10, max_tokens=1000, max_cost_usd=0.01))
    b3.record_model_usage(10, 10, 0.02)
    with pytest.raises(BudgetExceededError) as exc_info3:
        b3.check()
    assert exc_info3.value.dimension == "cost_usd"


def test_secret_redaction_masks_openrouter_and_bearer_keys() -> None:
    fake_or = "sk-or-v1-" + ("a" * 32)
    assert "[REDACTED]" in redact_text(f"key={fake_or}")
    assert fake_or not in redact_text(f"key={fake_or}")
    assert redact_text("Authorization: Bearer abcdefghijklmnopqrstuvwx") == (
        "Authorization: Bearer [REDACTED]"
    )
    redacted = redact_data({"api_key": "super-secret", "nested": {"msg": fake_or}})
    assert redacted["api_key"] == "[REDACTED]"
    assert fake_or not in redacted["nested"]["msg"]
