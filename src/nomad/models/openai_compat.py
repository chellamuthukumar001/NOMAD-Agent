"""OpenAI-compatible async HTTP provider (OpenRouter, OpenAI, vLLM, Ollama /v1)."""

from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Any

import httpx

from nomad.core.errors import ProviderError
from nomad.core.models import Message, ModelResponse, ToolCall
from nomad.models.pricing import estimate_cost_usd

_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


class OpenAICompatibleProvider:
    """Calls any `/chat/completions` OpenAI-compatible API including OpenRouter."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        default_model: str,
        provider_name: str = "openai_compat",
        extra_headers: dict[str, str] | None = None,
        timeout_s: float = 60.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._default_model = default_model
        self._provider_name = provider_name
        self._extra_headers = dict(extra_headers or {})
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._external_client = client

    @property
    def name(self) -> str:
        return self._provider_name

    @property
    def default_model(self) -> str:
        return self._default_model

    def _build_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json", **self._extra_headers}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _serialize_message(self, msg: Message) -> dict[str, Any]:
        payload: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "assistant" and msg.tool_calls:
            payload["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments),
                    },
                }
                for tc in msg.tool_calls
            ]
        if msg.role == "tool":
            if msg.tool_call_id:
                payload["tool_call_id"] = msg.tool_call_id
            if msg.name:
                payload["name"] = msg.name
        return payload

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
        target_model = model or self._default_model
        body: dict[str, Any] = {
            "model": target_model,
            "messages": [self._serialize_message(m) for m in messages],
            "temperature": temperature,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if response_format is not None:
            body["response_format"] = response_format

        url = f"{self._base_url}/chat/completions"
        headers = self._build_headers()

        if self._external_client is not None:
            return await self._request_with_retries(
                self._external_client, url, headers, body, target_model
            )

        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            return await self._request_with_retries(client, url, headers, body, target_model)

    async def _request_with_retries(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        body: dict[str, Any],
        target_model: str,
    ) -> ModelResponse:
        last_error: ProviderError | None = None
        for attempt in range(self._max_retries + 1):
            started = time.perf_counter()
            try:
                resp = await client.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = ProviderError(
                    f"Network error calling {self._provider_name}: {exc}",
                    retryable=True,
                )
            else:
                latency_ms = (time.perf_counter() - started) * 1000.0
                if resp.status_code == 200:
                    return self._parse_response(resp.json(), target_model, latency_ms)

                retryable = resp.status_code in _RETRYABLE_STATUS_CODES
                snippet = resp.text[:400]
                last_error = ProviderError(
                    f"{self._provider_name} returned HTTP {resp.status_code}: {snippet}",
                    status_code=resp.status_code,
                    retryable=retryable,
                )
                if not retryable:
                    raise last_error

            if attempt < self._max_retries:
                backoff = min(8.0, (0.5 * (2**attempt)) + random.uniform(0.0, 0.25))
                await asyncio.sleep(backoff)

        assert last_error is not None
        raise last_error

    def _parse_response(
        self,
        data: dict[str, Any],
        requested_model: str,
        latency_ms: float,
    ) -> ModelResponse:
        if "error" in data and not data.get("choices"):
            err = data["error"]
            msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            raise ProviderError(f"{self._provider_name} error payload: {msg}", retryable=False)

        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(
                f"{self._provider_name} returned empty choices payload.",
                retryable=False,
                details={"raw_keys": list(data.keys())},
            )

        choice = choices[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        if isinstance(content, list):
            # Normalize multipart content blocks if a routed model returns a list.
            content = "\n".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )

        tool_calls: list[ToolCall] = []
        for idx, raw_tc in enumerate(message.get("tool_calls") or []):
            fn = raw_tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            args = _parse_tool_arguments(raw_args)
            tool_calls.append(
                ToolCall(
                    id=str(raw_tc.get("id") or f"call_{idx}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )

        usage = data.get("usage") or {}
        input_tokens = int(usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or 0)
        reported_cost = usage.get("cost")
        resolved_model = str(data.get("model") or requested_model)
        cost_usd = estimate_cost_usd(
            resolved_model,
            input_tokens,
            output_tokens,
            reported_cost=float(reported_cost) if isinstance(reported_cost, (int, float)) else None,
        )

        return ModelResponse(
            content=str(content),
            tool_calls=tool_calls,
            model=resolved_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=round(latency_ms, 2),
            finish_reason=choice.get("finish_reason"),
            raw_payload=data,
        )


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        stripped = raw_args.strip()
        if not stripped:
            return {}
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ProviderError(
                f"Malformed JSON in tool call arguments: {stripped[:200]}",
                retryable=False,
            ) from exc
        if not isinstance(parsed, dict):
            raise ProviderError(
                f"Tool call arguments must be a JSON object, got {type(parsed).__name__}.",
                retryable=False,
            )
        return parsed
    return {}
