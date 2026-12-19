"""Provider-neutral LLM interface."""

from __future__ import annotations

from typing import Any, Protocol

from nomad.core.models import Message, ModelResponse


class ModelProvider(Protocol):
    """Unified interface implemented by OpenRouter, OpenAI-compatible, Ollama, and Mock."""

    @property
    def name(self) -> str: ...

    @property
    def default_model(self) -> str: ...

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
        """Execute a single chat completion request."""
        ...
