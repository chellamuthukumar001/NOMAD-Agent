"""Model provider layer: protocol, OpenRouter/OpenAI-compatible adapter, mock, and pricing."""

from nomad.models.factory import build_provider
from nomad.models.mock import MockProvider
from nomad.models.openai_compat import OpenAICompatibleProvider
from nomad.models.protocol import ModelProvider
from nomad.models.structured import generate_structured

__all__ = [
    "MockProvider",
    "ModelProvider",
    "OpenAICompatibleProvider",
    "build_provider",
    "generate_structured",
]
