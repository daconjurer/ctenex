"""Every golden scenario again, through the dispatcher and Postgres.

The scenario's own expectations must still hold, and what Postgres ends up with must
be the book the engine ended up with: the live orders and the trades. The journaled
commands, replayed through a fresh engine, must make the same trades and book again.
"""

import asyncio
from dataclasses import fields
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ctenex.core.db.async_session import AsyncSessionStream, DatabaseManager
from ctenex.domain.commands import PlaceOrder
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import Trade
from ctenex.domain.engine.replay import replay
from ctenex.domain.enums import OpenOrderStatus
from ctenex.domain.outcomes import PlaceOrderOutcome
from ctenex.domain.persistence.reader import CommandReader
from ctenex.domain.persistence.tables import OrderRow, TradeRow
from ctenex.domain.persistence.writer import PostgresPersistence
from ctenex.seed import SEEDED_CONTRACTS
from ctenex.settings.application import get_app_settings
from tests.fixtures.scenario_runner import run_scenario

SCENARIOS = sorted((Path(__file__).parent / "files").glob("*.yaml"))
LIVE = [OpenOrderStatus.OPEN, OpenOrderStatus.PARTIALLY_FILLED]


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario_through_postgres(path: Path):
    # One loop for the whole scenario, in this thread: the engine belongs to it
    with asyncio.Runner() as runner:
        pg = create_async_engine(str(get_app_settings().db.uri), poolclass=NullPool)
        runner.run(DatabaseManager.drop_db(pg))
        runner.run(DatabaseManager.setup_db(pg))
        sessions = async_sessionmaker(pg, expire_on_commit=False)

        # Setup
        engine = MatchingEngine()
        engine.start(SEEDED_CONTRACTS)
        persistence = PostgresPersistence(lambda _: sessions)
        dispatcher = Dispatcher(engine, persistence.save, persistence.save_cancel)
        returned: list[tuple[str, int, int]] = []

        def place_order(
            command: PlaceOrder,
            *,
            sequence: int,  # the dispatcher numbers its own cycles
            placed_at: datetime,  # and stamps its own time
        ) -> PlaceOrderOutcome:
            placed_order_outcome = runner.run(dispatcher.submit(command))
            returned.extend(
                (t.contract_id, t.sequence, t.fill) for t in placed_order_outcome.trades
            )
            return placed_order_outcome

        persisted = SimpleNamespace(
            place_order=place_order,
            cancel_order=lambda command: runner.run(dispatcher.cancel(command)),
            order_books=engine.order_books,
        )

        # Test
        result = run_scenario(path, cast(MatchingEngine, persisted))

        # Validation
        async def stored():
            async with sessions() as session:
                live = await session.execute(
                    select(
                        OrderRow.contract_id,
                        OrderRow.id,
                        OrderRow.remaining_quantity,
                    ).where(OrderRow.status.in_(LIVE)),
                )
                trades = await session.execute(
                    select(*(TradeRow.__table__.c[name] for name in TRADE_FIELDS)),
                )
                return (
                    {(r.contract_id, r.id): r.remaining_quantity for r in live},
                    {tuple(r) for r in trades},
                )

        async def replayed() -> tuple[MatchingEngine, list[Trade]]:
            fresh = MatchingEngine()
            fresh.start(SEEDED_CONTRACTS)
            # The scenario's own sessions, on this loop: a reader only opens one per read
            commands = CommandReader(cast(AsyncSessionStream, sessions))
            trades: list[Trade] = []
            for contract in SEEDED_CONTRACTS:
                cycles = [c async for c in commands.stream_cycles(contract)]
                trades += replay(fresh, cycles)
            return fresh, trades

        live, journalled = runner.run(stored())
        fresh, replayed_trades = runner.run(replayed())
        book = {
            (o.contract_id, o.id): o.remaining_quantity
            for contract_book in engine.order_books.values()
            for o in contract_book.get_orders()
        }
        runner.run(DatabaseManager.drop_db(pg))
        runner.run(pg.dispose())

    assert result.ok, f"\n{result.diff}"
    assert live == book
    assert {t[:3] for t in journalled} == set(returned)
    assert {_values(t) for t in replayed_trades} == journalled
    assert _resting(fresh) == _resting(engine)


TRADE_FIELDS = [f.name for f in fields(Trade)]


def _values(trade: Trade) -> tuple[object, ...]:
    return tuple(getattr(trade, name) for name in TRADE_FIELDS)


def _resting(engine: MatchingEngine):
    """Each book's resting orders in queue order, with what is left of each."""
    return {
        contract: [(o.id, o.remaining_quantity) for o in book.get_orders()]
        for contract, book in engine.order_books.items()
    }
