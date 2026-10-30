from contextlib import AsyncExitStack, asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator:
    # Each resource registers its cleanup as it is taken, and the stack undoes them in
    # reverse on shutdown and on a failed startup alike (a crossed book, a database
    # error), so a process that survives the failure can start again.
    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(db_connection.close_engine)
        # Contracts are reference data seeded by the `migrate` service, which compose
        # runs before the app starts.
        contract_reader = ContractReader(get_async_session)
        await refresh_contracts(app, contract_reader)

        # One process owns the contracts: the live book is in memory and writes
        # through to Postgres once per match cycle, so a second writer would diverge.
        ownership = ContractOwnership(db_connection.get_engine())
        await cleanup.enter_async_context(ownership.owning(ContractCode))
        engine = MatchingEngine()
        engine.start()
        cleanup.callback(engine.stop)
        persistence = PostgresPersistence(db_connection.get_session_factory())
        dispatcher = Dispatcher(engine, persistence.save, persistence.save_cancel)
        # Owned first, so no other process changes the orders while they load
        order_reader = OrderReader(get_async_session)
        await rebuild(dispatcher, order_reader.stream_live_orders())
        app.state.exchange = ExchangeService(
            dispatcher,
            order_reader,
            TradeReader(get_async_session),
            contract_reader,
        )
        yield
