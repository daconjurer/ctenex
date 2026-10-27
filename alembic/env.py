import asyncio

from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from alembic import context
from ctenex.core.db.base import Base
from ctenex.domain.persistence import (
    tables,  # noqa: F401  (registers the tables on Base.metadata)
)
from ctenex.settings.application import get_app_settings


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_schemas=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_async_engine(str(get_app_settings().db.uri), poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


# ponytail: online mode only (no `--sql` script output); add the offline branch if a DBA needs SQL.
asyncio.run(run_async_migrations())
