import asyncpg
from fastapi import Request
from psycopg_pool import AsyncConnectionPool

from config import get_settings


async def create_asyncpg_pool() -> asyncpg.Pool:
    settings = get_settings()
    return await asyncpg.create_pool(
        dsn=settings.supabase_db_url,
        min_size=2,
        max_size=10,
        command_timeout=30,
    )


async def create_checkpoint_pool() -> AsyncConnectionPool:
    settings = get_settings()
    pool = AsyncConnectionPool(
        conninfo=settings.supabase_db_url,
        min_size=1,
        max_size=5,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0},
    )
    await pool.open()
    return pool


def get_pool(request: Request) -> asyncpg.Pool:
    return request.app.state.pool
