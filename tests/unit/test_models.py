"""Unit tests for pricing, MockProvider, OpenAICompatibleProvider, and structured output."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

from nomad.core.errors import ProviderError, StructuredOutputError
from nomad.core.models import Message, ModelResponse
from nomad.models.mock import MockProvider
from nomad.models.openai_compat import OpenAICompatibleProvider
from nomad.models.pricing import estimate_cost_usd
from nomad.models.structured import generate_structured


def test_pricing_free_models_and_explicit_cost() -> None:
    assert estimate_cost_usd("openrouter/free", 5000, 2000) == 0.0
    assert estimate_cost_usd("meta-llama/llama-3.3-70b-instruct:free", 10_000, 5_000) == 0.0
    assert estimate_cost_usd("openai/gpt-4o-mini", 1_000_000, 1_000_000) == pytest.approx(0.75)
    assert estimate_cost_usd("openrouter/free", 100, 100, reported_cost=0.0123) == 0.0123


async def test_openai_compat_openrouter_headers_and_tool_calls() -> None:
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        payload = {
            "model": "qwen/qwen-2.5-coder-32b-instruct:free",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "tc_1",
                                "type": "function",
                                "function": {
                                    "name": "write_file",
                                    "arguments": json.dumps(
                                        {"path": "a.py", "content": "print(1)"}
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 40, "cost": 0.0},
        }
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://openrouter.ai/api/v1",
            api_key="test-key",
            default_model="openrouter/free",
            provider_name="openrouter",
            extra_headers={"HTTP-Referer": "https://example.com", "X-Title": "NOMAD"},
            client=client,
        )
        resp = await provider.generate([Message(role="user", content="write a script")])

    assert captured_headers["authorization"] == "Bearer test-key"
    assert captured_headers["x-title"] == "NOMAD"
    assert resp.model.endswith(":free")
    assert resp.cost_usd == 0.0
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "write_file"
    assert resp.tool_calls[0].arguments["path"] == "a.py"


async def test_openai_compat_retries_on_429_then_succeeds() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, text="rate limited")
        return httpx.Response(
            200,
            json={
                "model": "openrouter/free",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://openrouter.ai/api/v1",
            api_key="k",
            default_model="openrouter/free",
            max_retries=2,
            client=client,
        )
        resp = await provider.generate([Message(role="user", content="hi")])
    assert attempts == 2
    assert resp.content == "ok"


async def test_openai_compat_raises_non_retryable_on_401() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        provider = OpenAICompatibleProvider(
            base_url="https://openrouter.ai/api/v1",
            api_key="bad",
            default_model="openrouter/free",
            client=client,
        )
        with pytest.raises(ProviderError) as exc_info:
            await provider.generate([Message(role="user", content="hi")])
    assert not exc_info.value.retryable
    assert exc_info.value.status_code == 401


class _Plan(BaseModel):
    title: str
    steps: int


async def test_structured_output_repairs_bad_json() -> None:
    provider = MockProvider(
        responses=[
            ModelResponse(model="mock", content='{"title": "demo", "steps": "not-an-int"}'),
            ModelResponse(model="mock", content='```json\n{"title": "demo", "steps": 3}\n```'),
        ]
    )
    parsed, _, _, _ = await generate_structured(
        provider, [Message(role="user", content="make a plan")], _Plan, max_repair_attempts=1
    )
    assert parsed == _Plan(title="demo", steps=3)
    assert len(provider.calls) == 2


async def test_structured_output_exhausts_repairs() -> None:
    provider = MockProvider(
        responses=[
            ModelResponse(model="mock", content="not json"),
            ModelResponse(model="mock", content="still not json"),
        ]
    )
    with pytest.raises(StructuredOutputError):
        await generate_structured(
            provider, [Message(role="user", content="plan")], _Plan, max_repair_attempts=1
        )
