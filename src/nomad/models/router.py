"""Role-based model router with ordered fallback chains and circuit-breaker cooldowns."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from nomad.core.errors import ProviderError
from nomad.core.models import Message, ModelResponse
from nomad.models.protocol import ModelProvider

StepRole = Literal["planning", "critic", "routine_tool", "reflection", "default"]


@dataclass(frozen=True)
class RouteTarget:
    provider: ModelProvider
    model: str | None = None

    @property
    def key(self) -> str:
        return f"{self.provider.name}:{self.model or self.provider.default_model}"


class ModelRouter:
    """Routes calls by step role with automatic fallback and circuit-breaker cooldown."""

    def __init__(
        self,
        routes: dict[StepRole, Sequence[RouteTarget]],
        *,
        failure_threshold: int = 2,
        cooldown_s: float = 30.0,
    ) -> None:
        self._routes: dict[StepRole, list[RouteTarget]] = {
            role: list(targets) for role, targets in routes.items()
        }
        self._failure_threshold = max(1, failure_threshold)
        self._cooldown_s = cooldown_s
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    @property
    def name(self) -> str:
        return "router"

    @property
    def default_model(self) -> str:
        chain = self._routes.get("default") or next(iter(self._routes.values()), [])
        if not chain:
            return "unconfigured"
        t = chain[0]
        return t.model or t.provider.default_model

    def is_circuit_open(self, key: str) -> bool:
        until = self._open_until.get(key)
        if until is None:
            return False
        if time.monotonic() >= until:
            self._open_until.pop(key, None)
            self._failures[key] = 0
            return False
        return True

    def _record_success(self, key: str) -> None:
        self._failures[key] = 0
        self._open_until.pop(key, None)

    def _record_failure(self, key: str) -> None:
        count = self._failures.get(key, 0) + 1
        self._failures[key] = count
        if count >= self._failure_threshold:
            self._open_until[key] = time.monotonic() + self._cooldown_s

    async def generate(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
        role: StepRole = "default",
    ) -> ModelResponse:
        chain = self._routes.get(role) or self._routes.get("default") or []
        if not chain:
            raise ProviderError(f"No model routes configured for role '{role}'.")

        errors: list[str] = []
        # Try healthy targets first; if every circuit is open, still probe in order.
        ordered = [t for t in chain if not self.is_circuit_open(t.key)] or chain
        for target in ordered:
            try:
                resp = await target.provider.generate(
                    messages,
                    tools=tools,
                    model=model or target.model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=response_format,
                )
                self._record_success(target.key)
                return resp
            except ProviderError as exc:
                self._record_failure(target.key)
                errors.append(f"{target.key}: {exc}")
                continue

        raise ProviderError(
            f"All model routes failed for role '{role}': {' | '.join(errors)}",
            retryable=False,
        )
