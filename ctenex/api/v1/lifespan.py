from collections.abc import AsyncGenerator, Callable, Iterable
from contextlib import aclosing, asynccontextmanager

from fastapi import FastAPI
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ctenex.api.v1.service import ExchangeService
from ctenex.core.db.async_session import db_connection, get_async_session
from ctenex.domain.engine.dispatcher import Dispatcher, Owned
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId
from ctenex.domain.engine.recovery import rebuild
from ctenex.domain.persistence.ownership import ContractOwnership
from ctenex.domain.persistence.reader import (
    CommandReader,
    ContractReader,
    OrderReader,
    TradeReader,
)
from ctenex.domain.persistence.writer import PostgresPersistence
from ctenex.settings.application import get_app_settings


async def refresh_contracts(app: FastAPI, reader: ContractReader) -> None:
    """(Re)load the contract registry into `app.state.contracts`.

    Order validation reads it, so calling this again picks up contract changes for
    validation. The books, locks and ownership are built from it at startup only, so a
    newly onboarded contract trades after a restart. The registry is swapped in one
    assignment, so in-flight requests see either the old or the new one.
    """
    app.state.contracts = await reader.registry()


async def open_exchange(
    sessions: Callable[[ContractId], async_sessionmaker[AsyncSession]],
    contracts: ContractReader,
    contract_ids: Iterable[ContractId],
    owned: Owned,
) -> ExchangeService:
    """The exchange, with its books rebuilt from the live orders in Postgres.

    Each contract's sequence and time continue after its command journal's end, and
    a contract whose journal skips a sequence is logged as an error.

    Call it while owning the contracts, so no other process changes the orders while
    they load. Each contract's journal is written through `sessions`, and its writes
    are refused once `owned` turns false for it.
    """
    engine = MatchingEngine()
    engine.start(contract_ids)
    persistence = PostgresPersistence(sessions)
    dispatcher = Dispatcher(
        engine,
        persistence.save,
        persistence.save_cancel,
        owned=owned,
    )
    orders = OrderReader(get_async_session)
    commands = CommandReader(get_async_session)
    # Ids still continue after the highest sequence, so trading is safe; the journal
    # is not, and the gap is for an operator to explain
    for contract, skipped in (await commands.gaps()).items():
        logger.error(
            "contract {}: the command journal skips {} sequences",
            contract,
            skipped,
        )
    await rebuild(dispatcher, orders.stream_live_orders(), await commands.last_cycles())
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
        # writer would diverge from it. Each contract's lock and journal share one
        # connection, held for as long as the app serves, so they come from their own
        # engine rather than the request pool.
        contract_ids = list(app.state.contracts)
        owners = create_async_engine(str(get_app_settings().db.uri), poolclass=NullPool)
        ownership = ContractOwnership(owners)
        try:
            async with ownership.owning(contract_ids):
                app.state.exchange = await open_exchange(
                    ownership.sessions,
                    contracts,
                    contract_ids,
                    ownership.held,
                )
                yield
        finally:
            await owners.dispose()
