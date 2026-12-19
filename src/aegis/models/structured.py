"""Structured output generation with Pydantic v2 validation and bounded repair retries."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from aegis.core.errors import StructuredOutputError
from aegis.core.models import Message
from aegis.models.protocol import ModelProvider

T = TypeVar("T", bound=BaseModel)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL | re.IGNORECASE)


def _extract_json_text(text: str) -> str:
    stripped = text.strip()
    match = _JSON_FENCE_RE.search(stripped)
    if match:
        return match.group(1)
    # Try slicing from first '{' to last '}' if surrounded by prose.
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


async def generate_structured(
    provider: ModelProvider,
    messages: list[Message],
    schema: type[T],
    *,
    model: str | None = None,
    max_repair_attempts: int = 2,
) -> tuple[T, int, int, float]:
    """Generate and validate a Pydantic object; returns (value, in_tok, out_tok, cost_usd)."""
    json_schema = json.dumps(schema.model_json_schema(), indent=2)
    convo = list(messages)
    convo.append(
        Message(
            role="system",
            content=(
                "Respond ONLY with valid JSON matching this schema (no extra commentary):\n"
                f"{json_schema}"
            ),
        )
    )

    total_in = 0
    total_out = 0
    total_cost = 0.0
    last_err = ""

    for _attempt in range(max_repair_attempts + 1):
        resp = await provider.generate(
            convo,
            model=model,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        total_in += resp.input_tokens
        total_out += resp.output_tokens
        total_cost += resp.cost_usd

        candidate = _extract_json_text(resp.content)
        try:
            parsed = schema.model_validate_json(candidate)
            return parsed, total_in, total_out, total_cost
        except ValidationError as exc:
            last_err = str(exc)
            convo.append(Message(role="assistant", content=resp.content))
            convo.append(
                Message(
                    role="user",
                    content=(
                        "Your previous JSON did not match the required schema.\n"
                        f"Validation errors:\n{last_err}\n"
                        "Please return ONLY corrected valid JSON."
                    ),
                )
            )

    raise StructuredOutputError(
        f"Failed to parse {schema.__name__} after {max_repair_attempts + 1} attempts: {last_err}",
        retryable=False,
    )
