"""OpenTelemetry span emission + persistent TraceEvent recording."""

from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

from aegis.core.ids import new_span_id
from aegis.core.models import TraceEvent, TraceKind
from aegis.observability.logging import redact_data
from aegis.storage.protocols import StorageProtocol

logger = logging.getLogger(__name__)

_OTEL_CONFIGURED = False


def configure_otel(*, console_export: bool = False) -> None:
    """Initialize OpenTelemetry tracer provider once per process."""
    global _OTEL_CONFIGURED
    if _OTEL_CONFIGURED:
        return
    provider = TracerProvider()
    if console_export:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    _OTEL_CONFIGURED = True


class TaskTracer:
    """Records every step of a task to both OpenTelemetry and persistent Storage."""

    def __init__(
        self,
        storage: StorageProtocol,
        *,
        otel_enabled: bool = True,
    ) -> None:
        self._storage = storage
        self._otel_enabled = otel_enabled
        self._otel_tracer = trace.get_tracer("aegis")
        self._seq_cache: dict[UUID, int] = {}
        self._seq_lock = asyncio.Lock()

    async def _next_seq(self, task_id: UUID) -> int:
        async with self._seq_lock:
            if task_id not in self._seq_cache:
                self._seq_cache[task_id] = await self._storage.next_trace_seq(task_id)
            seq = self._seq_cache[task_id]
            self._seq_cache[task_id] = seq + 1
            return seq

    @contextmanager
    def span(self, name: str, attributes: dict[str, Any] | None = None) -> Any:
        """Open an OpenTelemetry span when enabled."""
        if not self._otel_enabled:
            yield new_span_id()
            return
        with self._otel_tracer.start_as_current_span(name) as otel_span:
            if attributes:
                for key, val in attributes.items():
                    if isinstance(val, (str, int, float, bool)):
                        otel_span.set_attribute(key, val)
            ctx = otel_span.get_span_context()
            span_id = f"{ctx.span_id:016x}" if ctx.span_id else new_span_id()
            yield span_id

    async def record(
        self,
        task_id: UUID,
        kind: TraceKind,
        data: dict[str, Any],
        *,
        span_id: str | None = None,
        parent_span_id: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
    ) -> TraceEvent:
        """Persist a redacted TraceEvent with strictly monotonic per-task seq."""
        event = TraceEvent(
            task_id=task_id,
            span_id=span_id or new_span_id(),
            parent_span_id=parent_span_id,
            seq=await self._next_seq(task_id),
            kind=kind,
            data=redact_data(data),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        await self._storage.append_trace(event)
        logger.debug(
            "trace %s seq=%d",
            kind.value,
            event.seq,
            extra={"task_id": str(task_id), "span_id": event.span_id, "event_kind": kind.value},
        )
        return event
