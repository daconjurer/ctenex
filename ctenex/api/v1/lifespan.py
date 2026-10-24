from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.core.db.async_session import db_connection, get_async_session
from ctenex.domain.order_book.contract.reader import contracts_reader


async def refresh_contracts(app: FastAPI) -> None:
    """(Re)load the supported contracts from the DB into `app.state.contracts`.

    Runs at startup, and can be called on demand to pick up contract changes
    without a restart. The registry is swapped in one assignment, so in-flight
    requests see either the old or the new one, never a partial load.
    """
    # ponytail: first 1000 contracts, page through if the set ever grows
    contracts = await contracts_reader.get_many(db=get_async_session, limit=1000)
    app.state.contracts = {c.contract_id: c for c in contracts}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    # Contracts are reference data seeded by the `migrate` service, which compose
    # runs before the app starts.
    await refresh_contracts(app)
    yield
    await db_connection.close_engine()
