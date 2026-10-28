from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.recovery import CrossedBookError, rebuild
from ctenex.domain.enums import OpenOrderStatus, OrderSide
from tests.fixtures.domain import limit_order

NOW = datetime(2025, 1, 1, tzinfo=UTC)
UK = ContractCode.UK_BL_MAR_25


def _dispatcher(clock=lambda: NOW) -> Dispatcher:
    engine = MatchingEngine()
    engine.start()
    return Dispatcher(engine, clock=clock)


def _resting(side: OrderSide, price: str, seconds: int, remaining: str = "10"):
    order = limit_order(uuid4(), side, price)
    order.placed_at = NOW + timedelta(seconds=seconds)
    order.remaining_quantity = Decimal(remaining)
    if order.remaining_quantity < order.quantity:
        order.status = OpenOrderStatus.PARTIALLY_FILLED
    return order


class TestRebuild:
    def test_orders_queue_in_placed_at_order_whatever_order_they_load_in(self):
        # Setup
        first, second, third = (_resting(OrderSide.BUY, "100", s) for s in (1, 2, 3))
        dispatcher = _dispatcher()

        # Test
        rebuild(dispatcher, [third, first, second])

        # Validation
        queue = dispatcher.engine.order_books[UK].bid_queues[Decimal("100")]
        assert [o.id for o in queue] == [first.id, second.id, third.id]

    async def test_a_rebuilt_book_matches_by_remaining_quantity_and_time_priority(
        self,
    ):
        # Setup: the older bid already traded 4 of its 10
        older = _resting(OrderSide.BUY, "100", 1, remaining="6")
        newer = _resting(OrderSide.BUY, "100", 2)
        dispatcher = _dispatcher()
        rebuild(dispatcher, [newer, older])

        # Test
        result = await dispatcher.submit(limit_order(uuid4(), OrderSide.SELL, "100"))

        # Validation
        assert [(t.buy_order_id, t.quantity) for t in result.trades] == [
            (older.id, Decimal("6")),
            (newer.id, Decimal("4")),
        ]

    @pytest.mark.parametrize("bid_price", ["100", "101"], ids=["locked", "crossed"])
    def test_a_crossed_book_fails_naming_the_contract_and_orders(self, bid_price):
        # Setup
        bid = _resting(OrderSide.BUY, bid_price, 1)
        ask = _resting(OrderSide.SELL, "100", 2)
        dispatcher = _dispatcher()

        # Test
        with pytest.raises(CrossedBookError) as e:
            rebuild(dispatcher, [bid, ask])

        # Validation: loading never matches, so the corrupt pair did not trade away
        assert UK.value in str(e.value)
        assert str(bid.id) in str(e.value) and str(ask.id) in str(e.value)
        assert dispatcher.engine.trades == []

    async def test_new_orders_stamp_after_the_rebuilt_ones_when_the_clock_is_behind(
        self,
    ):
        # Setup: the clock reads NOW, the newest rebuilt order is a minute later
        rebuilt = [_resting(OrderSide.BUY, "100", s) for s in (30, 60)]
        dispatcher = _dispatcher()
        rebuild(dispatcher, rebuilt)
        new = limit_order(uuid4(), OrderSide.BUY, "100")

        # Test
        await dispatcher.submit(new)

        # Validation
        assert new.placed_at > rebuilt[-1].placed_at
        queue = dispatcher.engine.order_books[UK].bid_queues[Decimal("100")]
        assert queue[-1].id == new.id
