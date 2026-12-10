"""Async PostgreSQL sessions for request and WebSocket handlers."""

import os
from collections.abc import AsyncIterator

from app.db.pool_config import PoolSettings
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


def database_url() -> str:
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("DATABASE_URL must be set")
    return value.replace("postgresql+psycopg://", "postgresql+psycopg_async://", 1)


_session_factory: async_sessionmaker[AsyncSession] | None = None


def session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        engine = create_async_engine(database_url(), **PoolSettings.from_env().engine_options())
        _session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return _session_factory


async def get_db() -> AsyncIterator[AsyncSession]:
    async with session_factory()() as db:
        yield db


# All HTTP consumers share one function-scoped session. FastAPI completes
# response serialization before closing it, then sends bytes without a DB lease.
# Streams/background jobs must open their own bounded session if added later.
request_db = Depends(get_db, scope="function")
