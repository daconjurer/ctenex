from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.engine.models import LimitOrder, MarketOrder
from ctenex.domain.engine.transitions import accept, cancel, fill
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    ProcessedOrderStatus,
)
from ctenex.domain.rules.orders import InvalidOrderError
from tests.fixtures.domain import limit_order, place_limit, place_market

PLACED_AT = datetime(2025, 3, 1, tzinfo=UTC)


class TestAccept:
    def test_a_limit_command_becomes_an_open_limit_order(self):
        # Setup
        command = place_limit(uuid4(), OrderSide.BUY, "100", "10")
        order_id = uuid4()

        # Test
        order = accept(command, order_id=order_id, placed_at=PLACED_AT)

        # Validation
        assert isinstance(order, LimitOrder)
        assert order.id == order_id
        assert order.placed_at == PLACED_AT
        assert order.contract_id == command.contract_id
        assert order.trader_id == command.trader_id
        assert order.side == command.side
        assert order.price == command.price
        assert order.quantity == order.remaining_quantity == command.quantity
        assert order.status == OpenOrderStatus.OPEN
        assert order.cancel_reason is None

    def test_a_market_command_becomes_a_market_order(self):
        # Test
        order = accept(
            place_market(uuid4(), OrderSide.SELL, "5"),
            order_id=uuid4(),
            placed_at=PLACED_AT,
        )

        # Validation
        assert isinstance(order, MarketOrder)
        assert order.remaining_quantity == order.quantity == Decimal(5)

    def test_an_order_that_would_break_a_rule_is_not_built(self):
        # Test and validation: a naive time, as a clock without a timezone gives
        with pytest.raises(InvalidOrderError, match="timezone"):
            accept(
                place_limit(uuid4(), OrderSide.BUY, "100"),
                order_id=uuid4(),
                placed_at=datetime(2025, 3, 1),
            )


class TestFill:
    def test_a_part_fill_leaves_the_order_partially_filled(self):
        # Setup
        order = limit_order(uuid4(), OrderSide.BUY, "100", "10")

        # Test
        fill(order, Decimal(4))

        # Validation
        assert order.remaining_quantity == 6
        assert order.status == OpenOrderStatus.PARTIALLY_FILLED

    def test_filling_what_is_left_fills_the_order(self):
        # Setup
        order = limit_order(uuid4(), OrderSide.BUY, "100", "10")
        fill(order, Decimal(4))

        # Test
        fill(order, Decimal(6))

        # Validation
        assert order.remaining_quantity == 0
        assert order.status == ProcessedOrderStatus.FILLED


@pytest.mark.parametrize("reason", list(CancelReason))
def test_cancel_records_the_reason_and_keeps_what_was_left(reason: CancelReason):
    # Setup
    order = limit_order(uuid4(), OrderSide.SELL, "100", "10")
    fill(order, Decimal(3))

    # Test
    cancel(order, reason)

    # Validation
    assert order.status == ProcessedOrderStatus.CANCELLED
    assert order.cancel_reason == reason
    assert order.remaining_quantity == 7
