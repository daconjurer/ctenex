from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.core.db.async_session import db_connection, get_async_session
from ctenex.domain.order_book.contract.reader import contracts_reader


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    # Supported contracts by id, loaded once: they are reference data seeded by the
    # `migrate` service, which compose runs before the app starts.
    # ponytail: first 1000 contracts and never refreshed (restart to pick up
    # changes); page through / add a refresh if the set grows or becomes editable.
    contracts = await contracts_reader.get_many(db=get_async_session, limit=1000)
    app.state.contracts = {c.contract_id: c for c in contracts}
    yield
    await db_connection.close_engine()
