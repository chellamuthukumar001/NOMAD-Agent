"""PostgreSQL + pgvector backend config and connection factory (Phase 4).

Install optional extra: `uv sync --extra postgres`.
Schema SQL lives at `src/aegis/storage/migrations/001_init.sql`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

MIGRATION_PATH = Path(__file__).parent / "migrations" / "001_init.sql"


class PostgresStorageConfig:
    """Validated connection parameters for Postgres + pgvector deployment."""

    def __init__(self, dsn: str, *, min_pool_size: int = 2, max_pool_size: int = 10) -> None:
        if not dsn or not dsn.startswith(("postgres://", "postgresql://")):
            raise ValueError(f"Invalid Postgres DSN: {dsn!r}")
        self.dsn = dsn
        self.min_pool_size = min_pool_size
        self.max_pool_size = max_pool_size

    def load_migration_sql(self) -> str:
        return MIGRATION_PATH.read_text(encoding="utf-8")

    async def create_pool(self) -> Any:
        try:
            import asyncpg
        except ImportError as exc:
            raise RuntimeError(
                "asyncpg is not installed. Run `uv sync --extra postgres` to enable Postgres."
            ) from exc
        pool = await asyncpg.create_pool(
            dsn=self.dsn, min_size=self.min_pool_size, max_size=self.max_pool_size
        )
        async with pool.acquire() as conn:
            await conn.execute(self.load_migration_sql())
        return pool
