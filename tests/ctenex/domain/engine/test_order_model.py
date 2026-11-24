from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from ctenex.domain.engine.models import LimitOrder, MarketOrder
from ctenex.domain.enums import OpenOrderStatus, OrderSide, OrderType
from ctenex.seed import UK_BL_MAR_25


class TestOrder:
    def test_order_creation(self):
        order = LimitOrder(
            id=1,
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("a0130b4b-5f77-4703-9a18-1af5a87cc8eb"),
            side=OrderSide.BUY,
            price=Decimal("152.50"),
            quantity=Decimal("5.0"),
            remaining_quantity=Decimal("5.0"),
            placed_at=datetime(2025, 3, 1, tzinfo=UTC),
        )

        assert order.id == 1
        assert order.contract_id == UK_BL_MAR_25
        assert order.trader_id == UUID("a0130b4b-5f77-4703-9a18-1af5a87cc8eb")
        assert order.side == OrderSide.BUY
        assert order.type == OrderType.LIMIT
        assert order.price == Decimal("152.50")
        assert order.quantity == Decimal("5.0")
        assert order.placed_at == datetime(2025, 3, 1, tzinfo=UTC)
        assert order.status == OpenOrderStatus.OPEN
        assert order.remaining_quantity == Decimal("5.0")


def test_a_market_order_with_a_price_is_refused():
    with pytest.raises(ValidationError, match="price"):
        MarketOrder(
            id=1,
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("a0130b4b-5f77-4703-9a18-1af5a87cc8eb"),
            side=OrderSide.BUY,
            quantity=Decimal("5.0"),
            remaining_quantity=Decimal("5.0"),
            placed_at=datetime(2025, 3, 1, tzinfo=UTC),
            price=Decimal("152.50"),  # pyright: ignore[reportCallIssue]
        )
