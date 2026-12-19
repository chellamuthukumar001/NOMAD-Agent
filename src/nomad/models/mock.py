"""Deterministic mock provider for unit tests, integration tests, and offline demos."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from typing import Any

from nomad.core.errors import ProviderError
from nomad.core.models import Message, ModelResponse

MockResponder = Callable[[list[Message], list[dict[str, Any]] | None], ModelResponse]


class MockProvider:
    """Queue- or callback-driven mock ModelProvider that records every invocation."""

    def __init__(
        self,
        responses: Iterable[ModelResponse | Exception] | None = None,
        *,
        responder: MockResponder | None = None,
        model: str = "mock",
    ) -> None:
        self._queue: deque[ModelResponse | Exception] = deque(responses or [])
        self._responder = responder
        self._model = model
        self.calls: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return "mock"

    @property
    def default_model(self) -> str:
        return self._model

    def enqueue(self, *items: ModelResponse | Exception) -> None:
        """Append scripted responses or exceptions to the queue."""
        self._queue.extend(items)

    async def generate(
        self,
        messages: list[Message],
        *,
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> ModelResponse:
        self.calls.append(
            {
                "messages": list(messages),
                "tools": tools,
                "model": model or self._model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": response_format,
            }
        )
        if self._queue:
            item = self._queue.popleft()
            if isinstance(item, Exception):
                raise item
            return item
        if self._responder is not None:
            return self._responder(messages, tools)
        raise ProviderError("MockProvider has no scripted responses remaining.")
