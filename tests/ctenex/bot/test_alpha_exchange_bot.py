from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from ctenex.api.v1.schemas.order import OrderGetResponse
from ctenex.bot.bots.alpha.exchange_bot import best_bid_and_ask_for_limit_orders
from ctenex.domain.enums import OpenOrderStatus, OrderSide, OrderType


def _order(side: OrderSide, type: OrderType, price: str | None) -> OrderGetResponse:
    return OrderGetResponse(
        id=uuid4(),
        contract_id="UK-BL-MAR-25",
        trader_id=uuid4(),
        side=side,
        type=type,
        price=Decimal(price) if price else None,
        quantity=Decimal("10"),
        status=OpenOrderStatus.OPEN,
        remaining_quantity=Decimal("10"),
        placed_at=datetime.now(UTC),
    )


def test_best_bid_and_ask_ignore_market_orders_without_a_price():
    # Setup
    orders = [
        _order(OrderSide.BUY, OrderType.LIMIT, "99"),
        _order(OrderSide.SELL, OrderType.LIMIT, "101"),
        _order(OrderSide.BUY, OrderType.MARKET, None),
        _order(OrderSide.SELL, OrderType.MARKET, None),
    ]

    # Test
    best_bid, best_ask = best_bid_and_ask_for_limit_orders(orders)

    # Validation
    assert (best_bid, best_ask) == (Decimal("99"), Decimal("101"))


def test_best_bid_and_ask_are_zero_when_there_are_only_market_orders():
    # Setup
    orders = [_order(OrderSide.BUY, OrderType.MARKET, None)]

    # Test
    best_bid, best_ask = best_bid_and_ask_for_limit_orders(orders)

    # Validation
    assert (best_bid, best_ask) == (Decimal("0"), Decimal("0"))
