"""Async SQLAlchemy engine/session management for the money database."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from .. import logging_setup
from .tables import Base

logger = logging.getLogger(__name__)


async def locked[T](session: AsyncSession, table: type[T], key: str) -> T | None:
    """A row that is about to change, kept from everybody else until this transaction ends. It is read again, also when the
    transaction knows it already: somebody may have changed it before we got the lock."""
    await session.flush()
    return await session.get(table, key, with_for_update=True, populate_existing=True)


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.url = url
        # Without the values in errors: they are people's words and numbers, and errors go to the log.
        kwargs: dict[str, Any] = {"echo": echo, "hide_parameters": True}
        if url.startswith("sqlite"):
            if ":memory:" in url or url.endswith("://"):
                kwargs.update(poolclass=StaticPool, connect_args={"check_same_thread": False})
            else:
                kwargs.update(connect_args={"timeout": 30})
        else:
            kwargs.update(pool_pre_ping=True, pool_size=5, max_overflow=10, pool_recycle=1800)
        self.engine: AsyncEngine = create_async_engine(url, **kwargs)
        if self.dialect == "sqlite":
            event.listen(self.engine.sync_engine, "connect", _sqlite_pragmas)
        event.listen(self.engine.sync_engine, "before_cursor_execute", _started)
        event.listen(self.engine.sync_engine, "after_cursor_execute", _finished)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    @property
    def dialect(self) -> str:
        return self.engine.dialect.name

    async def create_all(self) -> None:
        """Local/test convenience. Production schemas are managed by Alembic migrations."""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def dispose(self) -> None:
        await self.engine.dispose()

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session, session.begin():
            yield session

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessionmaker() as session:
            yield session


def _started(_conn: Any, _cursor: Any, _sql: str, _values: Any, context: Any, _many: bool) -> None:
    if context is not None:
        context.started_at = time.perf_counter()


def _finished(_conn: Any, _cursor: Any, sql: str, _values: Any, context: Any, _many: bool) -> None:
    """A slow question goes to the log without its values: those are people's data."""
    took = time.perf_counter() - getattr(context, "started_at", time.perf_counter())
    if took >= logging_setup.SLOW:
        logging_setup.log_event(
            logger, "slow query", logging.WARNING, ms=round(took * 1000), sql=" ".join(sql.split())[:400]
        )


def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()
