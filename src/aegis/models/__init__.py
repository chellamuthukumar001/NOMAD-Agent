"""Model provider layer: protocol, OpenRouter/OpenAI-compatible adapter, mock, and pricing."""

from aegis.models.factory import build_provider
from aegis.models.mock import MockProvider
from aegis.models.openai_compat import OpenAICompatibleProvider
from aegis.models.protocol import ModelProvider
from aegis.models.structured import generate_structured

__all__ = [
    "MockProvider",
    "ModelProvider",
    "OpenAICompatibleProvider",
    "build_provider",
    "generate_structured",
]
