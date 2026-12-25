"""PostgreSQL access: one pool shared by the app, the checkpointer and the memory store."""
from pathlib import Path
from typing import Any

from pgvector.psycopg import register_vector_async
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

Row = dict[str, Any]
Connection = AsyncConnection[Row]
Pool = AsyncConnectionPool[AsyncConnection[Row]]
_pool: Pool | None = None


async def open_pool(url: str) -> Pool:
    global _pool
    async with await AsyncConnection.connect(url, autocommit=True) as conn:
        # Two instances starting together must not create the schema at the same time.
        await conn.execute("SELECT pg_advisory_lock(4242)")
        await conn.execute(Path(__file__).with_name("schema.sql").read_bytes())
    _pool = AsyncConnectionPool(
        url, min_size=1, max_size=15, open=False, configure=register_vector_async,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": 0},
    )
    await _pool.open(wait=True)
    return _pool


def pool() -> Pool:
    assert _pool is not None, "database pool is not open"
    return _pool


async def fetch(sql: str, *args: object) -> list[Row]:
    async with pool().connection() as conn:
        return await (await conn.execute(sql, args)).fetchall()


async def fetch_one(sql: str, *args: object) -> Row | None:
    rows = await fetch(sql, *args)
    return rows[0] if rows else None


async def execute(sql: str, *args: object) -> int:
    async with pool().connection() as conn:
        return (await conn.execute(sql, args)).rowcount
