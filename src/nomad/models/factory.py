"""Build a configured ModelProvider from Settings."""

from __future__ import annotations

from nomad.core.config import Settings
from nomad.core.errors import ConfigError
from nomad.models.mock import MockProvider
from nomad.models.openai_compat import OpenAICompatibleProvider
from nomad.models.protocol import ModelProvider


def build_provider(settings: Settings) -> ModelProvider:
    """Instantiate the configured model provider without hardcoding secrets."""
    if settings.provider == "mock":
        return MockProvider()

    if settings.provider == "openrouter":
        if (
            settings.openrouter_api_key is None
            or not settings.openrouter_api_key.get_secret_value()
        ):
            raise ConfigError(
                "OPENROUTER_API_KEY is not set. Add it to your environment or .env "
                "(get a free key at https://openrouter.ai/keys), or set NOMAD_PROVIDER=mock."
            )
        return OpenAICompatibleProvider(
            base_url=settings.openrouter_base_url,
            api_key=settings.openrouter_api_key.get_secret_value(),
            default_model=settings.openrouter_model,
            provider_name="openrouter",
            extra_headers={
                "HTTP-Referer": settings.openrouter_site_url,
                "X-Title": settings.openrouter_app_name,
                "X-OpenRouter-Title": settings.openrouter_app_name,
                "X-OpenRouter-Categories": settings.openrouter_categories,
            },
        )

    if settings.provider == "openai_compat":
        api_key = (
            settings.openai_compat_api_key.get_secret_value()
            if settings.openai_compat_api_key is not None
            else None
        )
        return OpenAICompatibleProvider(
            base_url=settings.openai_compat_base_url,
            api_key=api_key,
            default_model=settings.openai_compat_model,
            provider_name="openai_compat",
        )

    raise ConfigError(f"Unsupported provider: {settings.provider}")
