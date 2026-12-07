from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import LastCycle, LastCycles, LimitOrder
from ctenex.domain.engine.recovery import (
    CrossedBookError,
    UnorderedRebuildError,
    rebuild,
)
from ctenex.domain.enums import OpenOrderStatus, OrderSide
from ctenex.seed import DE_BL_MAR_25, SEEDED_CONTRACTS, UK_BL_MAR_25
from tests.fixtures.domain import discard, limit_order, place_limit

NOW = datetime(2025, 1, 1, tzinfo=UTC)
UK = UK_BL_MAR_25
DE = DE_BL_MAR_25


def _dispatcher(clock=lambda: NOW) -> Dispatcher:
    engine = MatchingEngine()
    engine.start(SEEDED_CONTRACTS)
    return Dispatcher(engine, discard, discard, clock=clock)


def _resting(
    side: OrderSide,
    price: str,
    seconds: int,
    remaining: str = "10",
    contract=UK,
):
    order = limit_order(uuid4(), side, price, contract=contract)
    order.placed_at = NOW + timedelta(seconds=seconds)
    order.remaining_quantity = Decimal(remaining)
    if order.remaining_quantity < order.quantity:
        order.status = OpenOrderStatus.PARTIALLY_FILLED
    return order


async def _stream(*orders: LimitOrder):
    for order in orders:
        yield order


async def _rebuild(dispatcher: Dispatcher, *orders: LimitOrder) -> None:
    """Rebuild from `orders`, as if their place commands were all the journal held."""
    last: LastCycles = {}
    for order in orders:
        seen = last.get(order.contract_id, LastCycle(0, order.placed_at))
        last[order.contract_id] = LastCycle(
            max(seen.sequence, order.id),
            max(seen.at, order.placed_at),
        )
    await rebuild(dispatcher, _stream(*orders), last)


class TestRebuild:
    async def test_orders_queue_in_the_order_they_arrive(self):
        # Setup
        first, second, third = (_resting(OrderSide.BUY, "100", s) for s in (1, 2, 3))
        dispatcher = _dispatcher()

        # Test
        await _rebuild(dispatcher, first, second, third)

        # Validation
        queue = dispatcher.engine.order_books[UK].bid_queues[Decimal(100)]
        assert list(queue) == [first.id, second.id, third.id]

    async def test_orders_out_of_time_priority_fail_the_rebuild(self):
        # Setup
        first, second = (_resting(OrderSide.BUY, "100", s) for s in (1, 2))

        # Test and validation
        with pytest.raises(UnorderedRebuildError) as e:
            await _rebuild(_dispatcher(), second, first)
        assert str(first.id) in str(e.value) and str(second.id) in str(e.value)

    async def test_time_priority_is_checked_per_contract(self):
        # Setup: a DE order placed earlier may arrive after a UK one
        uk = _resting(OrderSide.BUY, "100", 2)
        de = _resting(OrderSide.BUY, "100", 1, contract=DE)
        dispatcher = _dispatcher()

        # Test
        await _rebuild(dispatcher, uk, de)

        # Validation
        assert dispatcher.engine.get_order(de.contract_id, de.id) is de

    async def test_a_rebuilt_book_matches_by_remaining_quantity_and_time_priority(
        self,
    ):
        # Setup: the older bid already traded 4 of its 10
        older = _resting(OrderSide.BUY, "100", 1, remaining="6")
        newer = _resting(OrderSide.BUY, "100", 2)
        dispatcher = _dispatcher()
        await _rebuild(dispatcher, older, newer)

        # Test
        placed_order_outcome = await dispatcher.submit(
            place_limit(uuid4(), OrderSide.SELL, "100"),
        )

        # Validation
        assert [(t.buy_order_id, t.quantity) for t in placed_order_outcome.trades] == [
            (older.id, Decimal(6)),
            (newer.id, Decimal(4)),
        ]

    @pytest.mark.parametrize("bid_price", ["100", "101"], ids=["locked", "crossed"])
    async def test_a_crossed_book_fails_naming_the_contract_and_orders(self, bid_price):
        # Setup
        bid = _resting(OrderSide.BUY, bid_price, 1)
        ask = _resting(OrderSide.SELL, "100", 2)
        dispatcher = _dispatcher()

        # Test
        with pytest.raises(CrossedBookError) as e:
            await _rebuild(dispatcher, bid, ask)

        # Validation: loading never matches, so the corrupt pair did not trade away
        assert UK in str(e.value)
        assert str(bid.id) in str(e.value) and str(ask.id) in str(e.value)
        assert bid.remaining_quantity == bid.quantity
        assert ask.remaining_quantity == ask.quantity

    async def test_new_orders_stamp_after_the_rebuilt_ones_when_the_clock_is_behind(
        self,
    ):
        # Setup: the clock reads NOW, the newest rebuilt order is a minute later
        rebuilt = [_resting(OrderSide.BUY, "100", s) for s in (30, 60)]
        dispatcher = _dispatcher()
        await _rebuild(dispatcher, *rebuilt)
        # Test
        new = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        ).order

        # Validation
        assert new.placed_at > rebuilt[-1].placed_at
        queue = dispatcher.engine.order_books[UK].bid_queues[Decimal(100)]
        assert next(reversed(queue)) == new.id

    async def test_new_orders_are_numbered_after_the_journal_s_highest_sequence(self):
        # Setup: UK's journal reached 42, a fill or a cancel, so no live order shows
        # it; DE journaled nothing
        live = _resting(OrderSide.BUY, "100", 1)
        dispatcher = _dispatcher()
        await rebuild(
            dispatcher,
            _stream(live),
            {UK: LastCycle(max(live.id, 42), live.placed_at)},
        )

        # Test
        uk, de = [
            (
                await dispatcher.submit(
                    place_limit(uuid4(), OrderSide.BUY, "99", contract=contract),
                )
            ).order
            for contract in (UK, DE)
        ]

        # Validation
        assert uk.id == max(live.id, 42) + 1
        assert de.id == 1

    async def test_new_cycles_are_timed_after_the_journal_s_latest_time(self):
        # Setup: UK's last cycle was a cancel a minute ahead of the clock, and its
        # book is empty, so only the journal knows that time
        journal_end = NOW + timedelta(minutes=1)
        dispatcher = _dispatcher()
        await rebuild(dispatcher, _stream(), {UK: LastCycle(7, journal_end)})

        # Test
        new = (
            await dispatcher.submit(place_limit(uuid4(), OrderSide.BUY, "100"))
        ).order

        # Validation
        assert (new.id, new.placed_at > journal_end) == (8, True)
