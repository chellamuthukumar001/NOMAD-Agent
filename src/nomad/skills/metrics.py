"""Rolling skill metrics tracking and auto-demotion/rollback rules."""

from __future__ import annotations

from nomad.core.ids import utc_now
from nomad.core.models import SkillMetrics


def record_skill_outcome(
    metrics: SkillMetrics,
    *,
    succeeded: bool,
    cost_usd: float,
    latency_ms: float,
    failure_reason: str | None = None,
    window_size: int = 10,
) -> SkillMetrics:
    """Update rolling success rate, averages, and failure patterns after one task."""
    prev_total = metrics.total_uses
    metrics.total_uses += 1
    if succeeded:
        metrics.successes += 1

    metrics.recent_outcomes.append(succeeded)
    if len(metrics.recent_outcomes) > window_size:
        metrics.recent_outcomes = metrics.recent_outcomes[-window_size:]

    metrics.rolling_success_rate = round(
        sum(1 for ok in metrics.recent_outcomes if ok) / len(metrics.recent_outcomes), 4
    )
    metrics.avg_cost_usd = round(
        ((metrics.avg_cost_usd * prev_total) + max(0.0, cost_usd)) / metrics.total_uses, 8
    )
    metrics.avg_latency_ms = round(
        ((metrics.avg_latency_ms * prev_total) + max(0.0, latency_ms)) / metrics.total_uses, 2
    )
    metrics.last_used_at = utc_now()

    if not succeeded and failure_reason:
        metrics.failure_patterns.append(failure_reason[:160])
        metrics.failure_patterns = metrics.failure_patterns[-10:]
    return metrics


def should_auto_demote(
    metrics: SkillMetrics,
    *,
    min_samples: int = 3,
    demote_threshold: float = 0.70,
) -> bool:
    """Return True when rolling success rate falls below `demote_threshold`."""
    if len(metrics.recent_outcomes) < min_samples:
        return False
    return metrics.rolling_success_rate < demote_threshold
