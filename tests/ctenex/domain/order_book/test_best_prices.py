"""Regression tests for BUG-1: inverted best bid/ask in the DB-backed book.

`get_best_ask_price` must return the *lowest* live sell price and
`get_best_bid_price` the *highest* live buy price, ignoring orders that are
filled, cancelled or soft-deleted.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import (
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.order_book.model import order_book
from ctenex.domain.order_book.order.model import Order
from tests.fixtures.db import (
    async_session,  # noqa: F401
    engine,  # noqa: F401
    setup_and_teardown_db,  # noqa: F401
)

CONTRACT = ContractCode.UK_BL_MAR_25


def _order(
    side: OrderSide,
    price: str,
    *,
    status: OrderStatus = OpenOrderStatus.OPEN,
    is_deleted: bool = False,
) -> Order:
    quantity = Decimal("10.0")
    return Order(
        id=uuid4(),
        contract_id=CONTRACT,
        trader_id=uuid4(),
        side=side,
        type=OrderType.LIMIT,
        price=Decimal(price),
        quantity=quantity,
        remaining_quantity=quantity,
        status=status,
        is_deleted=is_deleted,
        placed_at=datetime.now(UTC),
    )


class TestBestPrices:
    async def test_best_ask_is_lowest_live_sell(self):
        for price in ("105.00", "100.00", "102.00"):
            await order_book.add_order(_order(OrderSide.SELL, price))

        # Noise that must be ignored: a lower price that is no longer live.
        await order_book.add_order(
            _order(OrderSide.SELL, "95.00", status=ProcessedOrderStatus.FILLED)
        )
        await order_book.add_order(
            _order(OrderSide.SELL, "96.00", status=ProcessedOrderStatus.CANCELLED)
        )
        await order_book.add_order(_order(OrderSide.SELL, "97.00", is_deleted=True))

        assert await order_book.get_best_ask_price(CONTRACT) == Decimal("100.00")

    async def test_best_bid_is_highest_live_buy(self):
        for price in ("90.00", "95.00", "92.00"):
            await order_book.add_order(_order(OrderSide.BUY, price))

        # Noise that must be ignored: a higher price that is no longer live.
        await order_book.add_order(
            _order(OrderSide.BUY, "99.00", status=ProcessedOrderStatus.FILLED)
        )
        await order_book.add_order(
            _order(OrderSide.BUY, "98.00", status=ProcessedOrderStatus.CANCELLED)
        )
        await order_book.add_order(_order(OrderSide.BUY, "97.00", is_deleted=True))

        assert await order_book.get_best_bid_price(CONTRACT) == Decimal("95.00")
