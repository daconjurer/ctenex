from contextlib import aclosing, asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ctenex.api.v1.service import ExchangeService
from ctenex.core.db.async_session import db_connection, get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.recovery import rebuild
from ctenex.domain.persistence.ownership import ContractOwnership
from ctenex.domain.persistence.reader import ContractReader, OrderReader, TradeReader
from ctenex.domain.persistence.writer import PostgresPersistence


async def refresh_contracts(app: FastAPI, reader: ContractReader) -> None:
    """(Re)load the supported contracts from the DB into `app.state.contracts`.

    Runs at startup, and can be called on demand to pick up contract changes
    without a restart. The registry is swapped in one assignment, so in-flight
    requests see either the old or the new one, never a partial load.
    """
    # ponytail: first 1000 contracts, page through if the set ever grows
    contracts = await reader.get_many(limit=1000)
    app.state.contracts = {c.contract_id: c for c in contracts}


async def open_exchange(
    sessions: async_sessionmaker[AsyncSession],
    contracts: ContractReader,
) -> ExchangeService:
    """The exchange, with its books rebuilt from the live orders in Postgres.

    Call it while owning the contracts, so no other process changes the orders while
    they load.
    """
    engine = MatchingEngine()
    engine.start()
    persistence = PostgresPersistence(sessions)
    dispatcher = Dispatcher(engine, persistence.save, persistence.save_cancel)
    orders = OrderReader(get_async_session)
    await rebuild(dispatcher, orders.stream_live_orders())
    return ExchangeService(
        dispatcher,
        orders,
        TradeReader(get_async_session),
        contracts,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # Each scope is released on shutdown and on a failed startup alike (a crossed
    # book, a database error), so a process that survives the failure can start again.
    async with aclosing(db_connection):
        # Contracts are reference data seeded by the `migrate` service, which compose
        # runs before the app starts.
        contracts = ContractReader(get_async_session)
        await refresh_contracts(app, contracts)

        # One process owns the contracts while it serves them: the live book is in
        # memory and writes through to Postgres once per match cycle, so a second
        # writer would diverge from it. The locks live on a pooled connection, so they
        # are released before the pool closes.
        async with ContractOwnership(db_connection.get_engine()).owning(ContractCode):
            app.state.exchange = await open_exchange(
                db_connection.get_session_factory(),
                contracts,
            )
            yield
