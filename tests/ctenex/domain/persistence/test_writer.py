from dataclasses import asdict
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from ctenex.core.db.async_session import DatabaseManager, create_custom_engine
from ctenex.domain.commands import CancelOrder
from ctenex.domain.engine.dispatcher import ContractHaltedError, Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import MAX_AMOUNT
from ctenex.domain.enums import CancelReason, OrderSide, ProcessedOrderStatus
from ctenex.domain.persistence.tables import CommandRow, OrderRow, TradeRow
from ctenex.domain.persistence.writer import PostgresPersistence
from ctenex.seed import SEEDED_CONTRACTS
from ctenex.settings.application import get_app_settings
from tests.fixtures.domain import limit_order, place, place_limit, place_market


@pytest_asyncio.fixture
async def pg():
    # Schema work on throwaway connections, and a pooled engine for the test; fixtures
    # run in the test's event loop, so the engine is disposed where it connected
    uri = str(get_app_settings().db.uri)
    ddl = create_async_engine(uri, poolclass=NullPool)
    await DatabaseManager.drop_db(ddl)
    await DatabaseManager.setup_db(ddl)
    engine = create_custom_engine(uri)
    yield engine
    await engine.dispose()
    await DatabaseManager.drop_db(ddl)
    await ddl.dispose()


@pytest.fixture
def sessions(pg):
    return async_sessionmaker(pg, expire_on_commit=False)


def _dispatcher(sessions) -> Dispatcher:
    engine = MatchingEngine()
    engine.start(SEEDED_CONTRACTS)
    persistence = PostgresPersistence(lambda _: sessions)
    return Dispatcher(engine, persistence.save, persistence.save_cancel)


async def _rows(sessions, model):
    async with sessions() as session:
        return (await session.execute(select(model))).scalars().all()


class TestPostgresPersistence:
    async def test_a_cycle_lands_the_order_the_resting_update_and_the_trade(
        self,
        sessions,
    ):
        # Setup
        dispatcher = _dispatcher(sessions)
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100", "10"))
        ).order

        # Test
        buy = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100", "4"))
        ).order

        # Validation
        orders = {o.id: o for o in await _rows(sessions, OrderRow)}
        (trade,) = await _rows(sessions, TradeRow)
        assert orders[sell.id].remaining_quantity == Decimal(6)
        assert orders[sell.id].status == "partially_filled"
        assert orders[buy.id].status == "filled"
        assert (trade.buy_order_id, trade.sell_order_id) == (buy.id, sell.id)
        assert (trade.price, trade.quantity) == (Decimal(100), Decimal(4))

    async def test_the_largest_amount_the_api_accepts_lands(self, sessions):
        # Setup
        dispatcher = _dispatcher(sessions)
        largest = place_limit(uuid4(), OrderSide.SELL, str(MAX_AMOUNT), str(MAX_AMOUNT))

        # Test
        await dispatcher.submit(largest)

        # Validation
        (row,) = await _rows(sessions, OrderRow)
        assert (row.price, row.quantity) == (MAX_AMOUNT, MAX_AMOUNT)

    async def test_a_cycle_that_fills_many_orders_updates_them_in_one_statement(
        self,
        pg,
        sessions,
    ):
        # Setup: three sells; the buy fills two of them and part of the third
        dispatcher = _dispatcher(sessions)
        sell = place_limit(uuid4(), OrderSide.SELL, "100", "4")
        sells = [(await dispatcher.submit(sell)).order for _ in range(3)]
        updates: list[str] = []

        @event.listens_for(pg.sync_engine, "before_cursor_execute")
        def record(_conn, _cursor, statement: str, *_):
            if statement.startswith("UPDATE"):
                updates.append(statement)

        # Test
        await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100", "10"))

        # Validation
        rows = {o.id: o for o in await _rows(sessions, OrderRow)}
        assert [(rows[s.id].status, rows[s.id].remaining_quantity) for s in sells] == [
            ("filled", Decimal(0)),
            ("filled", Decimal(0)),
            ("partially_filled", Decimal(2)),
        ]
        assert all(rows[s.id].updated_at > rows[s.id].created_at for s in sells)
        assert len(updates) == 1

    async def test_a_market_order_lands_without_a_price(self, sessions):
        # Setup
        dispatcher = _dispatcher(sessions)
        await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100", "4"))
        # Test: fills 4 of the 10 against the book, the rest cannot rest
        placed_order_outcome = await dispatcher.submit(
            place_market(uuid4(), OrderSide.BUY, "10"),
        )

        # Validation
        row = {o.id: o for o in await _rows(sessions, OrderRow)}[
            placed_order_outcome.order.id
        ]
        assert row.price is None
        assert row.status == ProcessedOrderStatus.CANCELLED
        assert row.remaining_quantity == Decimal(6)
        assert row.cancel_reason == CancelReason.MARKET_REMAINDER

    async def test_a_self_match_cancel_lands_with_its_reason(self, sessions):
        # Setup
        dispatcher = _dispatcher(sessions)
        trader = uuid4()
        await dispatcher.submit(place_limit(trader, OrderSide.SELL, "100"))
        # Test
        buy = (await dispatcher.submit(place_limit(trader, OrderSide.BUY, "100"))).order

        # Validation
        row = {o.id: o for o in await _rows(sessions, OrderRow)}[buy.id]
        assert row.status == ProcessedOrderStatus.CANCELLED
        assert row.cancel_reason == CancelReason.SELF_TRADE

    async def test_a_cancel_lands(self, sessions):
        # Setup
        dispatcher = _dispatcher(sessions)
        sell = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.SELL, "100"))
        ).order

        # Test
        await dispatcher.cancel(
            CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
        )

        # Validation
        (row,) = await _rows(sessions, OrderRow)
        assert row.status == ProcessedOrderStatus.CANCELLED
        assert row.cancel_reason == CancelReason.USER
        assert row.updated_at > row.created_at

    async def test_each_cycle_journals_its_command_numbered_and_timed(self, sessions):
        # Setup
        dispatcher = _dispatcher(sessions)
        trader = uuid4()
        sell = (
            await dispatcher.submit(place_limit(trader, OrderSide.SELL, "100", "4"))
        ).order
        buy = (await dispatcher.submit(place_market(uuid4(), OrderSide.BUY, "1"))).order

        # Test
        await dispatcher.cancel(
            CancelOrder(contract_id=sell.contract_id, order_id=sell.id),
        )

        # Validation: the cancel's cycle placed nothing, so only its command shows it
        rows = sorted(await _rows(sessions, CommandRow), key=lambda r: r.sequence)
        columns = ("sequence", "kind", "trader_id", "type", "price", "order_id")
        assert [tuple(getattr(r, c) for c in columns) for r in rows] == [
            (sell.id, "place", trader, "limit", Decimal(100), None),
            (buy.id, "place", buy.trader_id, "market", None, None),
            (buy.id + 1, "cancel", None, None, None, sell.id),
        ]
        assert [r.at for r in rows[:2]] == [sell.placed_at, buy.placed_at]
        assert rows[1].at < rows[2].at
        assert {r.engine_version for r in rows} == {MatchingEngine.VERSION}

    async def test_the_schema_rejects_a_cancelled_order_without_a_reason(
        self,
        sessions,
    ):
        # Setup
        order = limit_order(uuid4(), OrderSide.SELL, "100")
        row = OrderRow(**asdict(order))
        row.status = ProcessedOrderStatus.CANCELLED

        # Test and validation
        with pytest.raises(IntegrityError) as e:
            async with sessions.begin() as session:
                session.add(row)
        assert "ck_orders_cancel_reason_iff_cancelled" in str(e.value)

    async def test_a_failed_cycle_leaves_no_partial_state_and_halts_the_contract(
        self,
        sessions,
    ):
        # Setup: the resting sell never reached Postgres, so the trade's foreign key fails
        # after the incoming order's insert and the resting update were already issued
        dispatcher = _dispatcher(sessions)
        place(dispatcher.engine, place_limit(uuid4(), OrderSide.SELL, "100"))

        # Test
        with pytest.raises(IntegrityError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))

        # Validation
        assert await _rows(sessions, CommandRow) == []
        assert await _rows(sessions, OrderRow) == []
        assert await _rows(sessions, TradeRow) == []
        with pytest.raises(ContractHaltedError):
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
