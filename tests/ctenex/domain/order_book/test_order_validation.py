from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import Contract, OrderSide, OrderType
from ctenex.domain.order_book.order.schemas import OrderAddRequest
from ctenex.domain.order_book.order.validation import (
    OrderValidationError,
    validate_order,
)

contract = Contract(tick_size=Decimal("0.05"), contract_size=Decimal("5"))


def make_request(**overrides) -> OrderAddRequest:
    fields = {
        "contract_id": ContractCode.UK_BL_MAR_25,
        "trader_id": uuid4(),
        "side": OrderSide.BUY,
        "type": OrderType.LIMIT,
        "price": Decimal("100.05"),
        "quantity": Decimal("10"),
        **overrides,
    }
    return OrderAddRequest(**fields)


def test_valid_limit_order_passes():
    validate_order(make_request(), contract)


def test_market_order_needs_no_price():
    validate_order(make_request(type=OrderType.MARKET, price=None), contract)


@pytest.mark.parametrize(
    "overrides",
    [
        {"contract_id": "NOPE"},
        {"quantity": Decimal("0")},
        {"quantity": Decimal("-5")},
        {"quantity": Decimal("7")},  # not a multiple of contract size 5
        {"price": None},
        {"price": Decimal("0")},
        {"price": Decimal("-0.05")},
        {"price": Decimal("100.03")},  # not a multiple of tick size 0.05
    ],
)
def test_invalid_order_is_rejected(overrides: dict):
    with pytest.raises(OrderValidationError):
        validate_order(make_request(**overrides), contract)


def test_missing_contract_is_rejected():
    with pytest.raises(OrderValidationError):
        validate_order(make_request(), None)
