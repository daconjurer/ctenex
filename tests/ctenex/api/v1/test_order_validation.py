from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.api.v1.schemas.order import OrderAddRequest
from ctenex.api.v1.validation import OrderValidationError, validate_order
from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import OrderSide, OrderType
from ctenex.domain.persistence.seed import build_contracts


@dataclass
class Rules:
    tick_size: Decimal
    contract_size: Decimal


contract = Rules(tick_size=Decimal("0.05"), contract_size=Decimal("5"))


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


SEEDED = {
    c.contract_id: Rules(tick_size=c.tick_size, contract_size=c.contract_size)
    for c in build_contracts()
}


@pytest.mark.parametrize(
    "price, quantity, accepted",
    [
        # 100.01 is a tick of the UK contracts but not of the German one (0.05)
        ("100.01", "5", {ContractCode.UK_BL_MAR_25, ContractCode.UK_BL_Q2_25}),
        # 3 is a multiple of the March contracts' size (1) but not of the Q2 one (5)
        ("100.05", "3", {ContractCode.UK_BL_MAR_25, ContractCode.DE_BL_MAR_25}),
    ],
)
def test_an_order_is_checked_against_the_rules_of_its_own_contract(
    price: str,
    quantity: str,
    accepted: set[ContractCode],
):
    for code, seeded in SEEDED.items():
        request = make_request(
            contract_id=code,
            price=Decimal(price),
            quantity=Decimal(quantity),
        )
        if code in accepted:
            validate_order(request, seeded)
        else:
            with pytest.raises(OrderValidationError):
                validate_order(request, seeded)
