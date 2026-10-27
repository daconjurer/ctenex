from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from ctenex.api.v1.service import ExchangeService
from ctenex.core.db.async_session import db_connection, get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.ownership import ContractOwnership
from ctenex.domain.engine.persistence import PostgresPersistence
from ctenex.domain.order_book.contract.reader import contracts_reader
from ctenex.domain.order_book.model import order_book
from ctenex.domain.order_book.trade.reader import trades_reader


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

    # One process owns the contracts: the live book is in memory and writes through
    # to Postgres once per match cycle, so a second writer would diverge from it.
    ownership = ContractOwnership(db_connection.get_engine())
    await ownership.acquire(ContractCode)
    engine = MatchingEngine()
    engine.start()
    persistence = PostgresPersistence(db_connection.get_session_factory())
    dispatcher = Dispatcher(engine, persistence.save, persistence.save_cancel)
    app.state.exchange = ExchangeService(dispatcher, order_book, trades_reader)
    yield
    engine.stop()
    await ownership.release()
    await db_connection.close_engine()
