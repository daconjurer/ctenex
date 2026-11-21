"""Every golden scenario again, through the dispatcher and Postgres.

The scenario's own expectations must still hold, and what Postgres ends up with must
be the book the engine ended up with: the live orders and the trades.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ctenex.core.db.async_session import DatabaseManager
from ctenex.domain.commands import PlaceOrder
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.enums import OpenOrderStatus
from ctenex.domain.outcomes import PlaceOrderOutcome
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
        # The scenario names its orders, so the dispatcher takes their ids from it
        next_ids: list[UUID] = []
        dispatcher = Dispatcher(
            engine,
            persistence.save,
            persistence.save_cancel,
            order_ids=next_ids.pop,
        )
        returned: list[UUID] = []

        def place_order(
            command: PlaceOrder,
            *,
            order_id: UUID,
            placed_at: datetime,  # the dispatcher stamps its own
        ) -> PlaceOrderOutcome:
            next_ids.append(order_id)
            placed_order_outcome = runner.run(dispatcher.submit(command))
            returned.extend(t.id for t in placed_order_outcome.trades)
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
                    select(OrderRow.id, OrderRow.remaining_quantity).where(
                        OrderRow.status.in_(LIVE),
                    ),
                )
                trades = await session.scalars(select(TradeRow.id))
                return {r.id: r.remaining_quantity for r in live}, set(trades)

        live, journalled = runner.run(stored())
        book = {
            o.id: o.remaining_quantity
            for contract_book in engine.order_books.values()
            for o in contract_book.get_orders()
        }
        runner.run(DatabaseManager.drop_db(pg))
        runner.run(pg.dispose())

    assert result.ok, f"\n{result.diff}"
    assert live == book
    assert journalled == set(returned)
