"""Redis-backed task queue & distributed lock interface (with in-memory dev fallback)."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from typing import Any, Protocol
from uuid import UUID


class TaskQueue(Protocol):
    async def enqueue(self, task_id: UUID) -> None: ...
    async def dequeue(self) -> UUID | None: ...
    async def size(self) -> int: ...


class InMemoryTaskQueue:
    """Zero-dependency FIFO queue for local dev and tests."""

    def __init__(self) -> None:
        self._items: deque[UUID] = deque()
        self._locks: dict[str, asyncio.Lock] = {}

    async def enqueue(self, task_id: UUID) -> None:
        self._items.append(task_id)

    async def dequeue(self) -> UUID | None:
        return self._items.popleft() if self._items else None

    async def size(self) -> int:
        return len(self._items)

    @asynccontextmanager
    async def acquire_lock(self, key: str) -> Any:
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            yield


class RedisTaskQueue:
    """Redis Streams/List queue used in Docker Compose / production deployments."""

    def __init__(self, redis_url: str, *, queue_key: str = "aegis:tasks") -> None:
        self._redis_url = redis_url
        self._queue_key = queue_key
        self._client: Any | None = None

    async def _get_client(self) -> Any:
        if self._client is None:
            try:
                import redis.asyncio as aioredis
            except ImportError as exc:
                raise RuntimeError(
                    "redis package is not installed. Run `uv sync --extra postgres`."
                ) from exc
            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    async def enqueue(self, task_id: UUID) -> None:
        client = await self._get_client()
        await client.rpush(self._queue_key, str(task_id))

    async def dequeue(self) -> UUID | None:
        client = await self._get_client()
        raw = await client.lpop(self._queue_key)
        return UUID(raw) if raw else None

    async def size(self) -> int:
        client = await self._get_client()
        return int(await client.llen(self._queue_key))
