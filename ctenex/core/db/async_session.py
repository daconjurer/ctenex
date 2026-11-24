from __future__ import annotations

from asyncio import current_task
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

from sqlalchemy import DDL, Connection, Table, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_scoped_session,
    async_sessionmaker,
    close_all_sessions,
    create_async_engine,
)

from ctenex.core.db.base import Base
from ctenex.settings.application import get_app_settings

db_settings = get_app_settings().db
env_settings = get_app_settings().environment


def create_custom_engine(uri: str) -> AsyncEngine:
    return create_async_engine(
        uri,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=0,
        pool_recycle=25,
        echo=env_settings == "dev",
    )


class DatabaseManager:
    @staticmethod
    @event.listens_for(Table, "before_create")
    def create_schema_if_not_exists(target: Table, connection: Connection, **_):
        connection.execute(DDL(f"CREATE SCHEMA IF NOT EXISTS {target.schema}"))

    @staticmethod
    async def setup_db(engine: AsyncEngine):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    @staticmethod
    async def drop_db(engine: AsyncEngine):
        await close_all_sessions()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            # Not a model table, but it would claim the dropped schema is migrated
            await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
            # No model's any more (0006), but a database migrated before keeps it
            await conn.execute(text("DROP SCHEMA IF EXISTS history CASCADE"))


class AsyncDatabaseConnection:
    """
    A synchronous database connection manager that provides
    SQLAlchemy scoped session objects. Sessions are thread-local
    scoped by default.
    """

    def __init__(
        self,
        engine: AsyncEngine | None = None,
    ) -> None:
        self._engine: AsyncEngine | None = engine
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    def get_engine(self) -> AsyncEngine:
        if not self._engine:
            self._engine = create_custom_engine(str(db_settings.uri))
        return self._engine

    async def close_engine(self) -> None:
        engine = self._engine
        self._engine = None
        self._session_factory = None
        if engine:
            await engine.dispose()

    async def aclose(self) -> None:
        """For `contextlib.aclosing`: the pool closes when the `async with` exits."""
        await self.close_engine()

    def get_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if not self._session_factory:
            self._session_factory = async_sessionmaker(
                bind=self.get_engine(),
                class_=AsyncSession,
                expire_on_commit=False,
            )
        return self._session_factory

    def get_session(
        self,
        current_scope: Callable = current_task,
    ) -> async_scoped_session[AsyncSession]:
        """
        Returns a scoped session object. The `scopefunc` argument is set to the
        current thread by default. This can be overridden by passing a callable
        that returns a unique identifier (for instance, for the current request or task).
        """
        return async_scoped_session(self.get_session_factory(), scopefunc=current_scope)

    async def test_connection(self) -> bool:
        try:
            async with self.get_engine().begin() as conn:
                await conn.execute(text("SELECT 1"))
                return True
        except SQLAlchemyError:
            return False


db_connection = AsyncDatabaseConnection()


class AsyncSessionProvider(Protocol):
    """Protocol for async session providers."""

    def get_session(
        self,
        current_scope: Callable,
    ) -> async_scoped_session[AsyncSession]: ...

    async def close_engine(self) -> None: ...


class AsyncSessionStream(Protocol):
    """Protocol for the get_async_session context manager."""

    def __call__(
        self,
        connection: AsyncDatabaseConnection = db_connection,
        current_scope: Callable = current_task,
    ) -> AbstractAsyncContextManager[async_scoped_session[AsyncSession]]: ...


@asynccontextmanager
async def get_async_session(
    connection: AsyncDatabaseConnection = db_connection,
    current_scope: Callable = current_task,
) -> AsyncIterator[async_scoped_session[AsyncSession]]:
    session: async_scoped_session[AsyncSession] | None = None

    try:
        session = connection.get_session(current_scope=current_scope)
        yield session
    except SQLAlchemyError:
        if session is not None:
            await session.rollback()
        raise
    finally:
        if session is not None:
            await session.close()
