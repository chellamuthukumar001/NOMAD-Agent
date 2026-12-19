"""Token cost estimation (per 1M tokens in USD).

OpenRouter free models (`openrouter/free` and any `*:free` ID) are always $0.00.
When OpenRouter returns an explicit `usage.cost` field, that value takes precedence.
"""

from __future__ import annotations

# Approximate USD per 1M (input, output) tokens for common paid fallback models.
_PRICING_PER_M: dict[str, tuple[float, float]] = {
    "openai/gpt-4o-mini": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
    "openai/gpt-4o": (2.50, 10.00),
    "gpt-4o": (2.50, 10.00),
    "anthropic/claude-3.5-sonnet": (3.00, 15.00),
    "anthropic/claude-3.5-haiku": (0.80, 4.00),
    "mock": (0.0, 0.0),
}


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    reported_cost: float | None = None,
) -> float:
    """Return USD cost for a call, honoring explicit provider cost when provided."""
    if reported_cost is not None and reported_cost >= 0:
        return round(float(reported_cost), 8)

    normalized = model.strip().lower()
    if normalized == "openrouter/free" or normalized.endswith(":free") or normalized == "mock":
        return 0.0

    rates = _PRICING_PER_M.get(normalized)
    if rates is None:
        return 0.0

    in_rate, out_rate = rates
    cost = (max(0, input_tokens) * in_rate + max(0, output_tokens) * out_rate) / 1_000_000
    return round(cost, 8)
