from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.engine.models import LimitOrder, MarketOrder, Order
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    ProcessedOrderStatus,
)
from ctenex.domain.rules.orders import (
    InvalidOrderError,
    broken_order_rules,
    check_order,
)
from ctenex.seed import UK_BL_MAR_25


def make_limit(**overrides) -> LimitOrder:
    fields = {
        "id": 1,
        "contract_id": UK_BL_MAR_25,
        "trader_id": uuid4(),
        "side": OrderSide.BUY,
        "price": Decimal(100),
        "quantity": Decimal(10),
        "remaining_quantity": Decimal(10),
        "placed_at": datetime(2025, 3, 1, tzinfo=UTC),
        **overrides,
    }
    return LimitOrder(**fields)


def make_market(**overrides) -> MarketOrder:
    fields = {
        "id": 1,
        "contract_id": UK_BL_MAR_25,
        "trader_id": uuid4(),
        "side": OrderSide.BUY,
        "quantity": Decimal(10),
        "remaining_quantity": Decimal(10),
        "placed_at": datetime(2025, 3, 1, tzinfo=UTC),
        **overrides,
    }
    return MarketOrder(**fields)


@pytest.mark.parametrize(
    "order",
    [
        make_limit(),
        make_market(),
        make_limit(status=OpenOrderStatus.PARTIALLY_FILLED, remaining_quantity=4),
        make_limit(status=ProcessedOrderStatus.FILLED, remaining_quantity=0),
        make_limit(
            status=ProcessedOrderStatus.CANCELLED,
            remaining_quantity=4,
            cancel_reason=CancelReason.USER,
        ),
        make_market(
            status=ProcessedOrderStatus.CANCELLED,
            remaining_quantity=6,
            cancel_reason=CancelReason.MARKET_REMAINDER,
        ),
    ],
    ids=[
        "open-limit",
        "open-market",
        "partially-filled",
        "filled",
        "cancelled-by-its-trader",
        "market-remainder-cancelled",
    ],
)
def test_an_order_that_keeps_every_rule_passes(order: Order):
    assert broken_order_rules(order) == ()
    check_order(order)


def test_a_limit_price_below_zero_is_not_a_rule_of_the_order():
    # How low a price may go is the contract's floor, checked on the place command
    assert broken_order_rules(make_limit(price=Decimal(-50))) == ()


@pytest.mark.parametrize(
    "order, message",
    [
        # Rule 1
        (
            make_limit(quantity=0, remaining_quantity=0),
            "The quantity must be positive",
        ),
        (
            make_limit(quantity=-5, remaining_quantity=0),
            "The quantity must be positive",
        ),
        # Rule 3
        (
            make_limit(remaining_quantity=11),
            "The remaining quantity must be within the quantity",
        ),
        (
            make_limit(remaining_quantity=-1),
            "The remaining quantity must be within the quantity",
        ),
        # Rule 4
        (
            make_limit(remaining_quantity=4),
            "An order that is open cannot have 4 of 10 remaining",
        ),
        (
            make_limit(status=OpenOrderStatus.PARTIALLY_FILLED),
            "An order that is partially_filled cannot have 10 of 10 remaining",
        ),
        (
            make_limit(status=OpenOrderStatus.PARTIALLY_FILLED, remaining_quantity=0),
            "An order that is partially_filled cannot have 0 of 10 remaining",
        ),
        (
            make_limit(status=ProcessedOrderStatus.FILLED, remaining_quantity=4),
            "An order that is filled cannot have 4 of 10 remaining",
        ),
        (
            make_limit(
                status=ProcessedOrderStatus.CANCELLED,
                remaining_quantity=0,
                cancel_reason=CancelReason.USER,
            ),
            "An order that is cancelled cannot have 0 of 10 remaining",
        ),
        # Rule 5
        (
            make_limit(status=ProcessedOrderStatus.CANCELLED),
            "Only a cancelled order has a cancel reason",
        ),
        (
            make_limit(cancel_reason=CancelReason.SELF_TRADE),
            "Only a cancelled order has a cancel reason",
        ),
        # Rule 6
        (
            make_market(placed_at=datetime(2025, 3, 1)),
            "The placing time must have a timezone",
        ),
    ],
)
def test_an_order_that_breaks_a_rule_is_refused_with_it(order: Order, message: str):
    # A remaining quantity outside the quantity also disagrees with any status, so
    # some orders break more than the rule under test
    assert message in broken_order_rules(order)
    with pytest.raises(InvalidOrderError) as e:
        check_order(order)
    assert message in e.value.broken


def test_every_rule_broken_is_reported_in_the_rules_order():
    # Breaks rule 1 and rule 6
    order = make_limit(
        quantity=0,
        remaining_quantity=0,
        placed_at=datetime(2025, 3, 1),
    )

    assert broken_order_rules(order) == (
        "The quantity must be positive",
        "The placing time must have a timezone",
    )
    with pytest.raises(InvalidOrderError) as e:
        check_order(order)
    assert e.value.broken == broken_order_rules(order)
    assert str(e.value) == (
        "The quantity must be positive; The placing time must have a timezone"
    )
