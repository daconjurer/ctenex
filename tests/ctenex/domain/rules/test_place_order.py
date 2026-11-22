from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import TypeAdapter

from ctenex.domain.commands import PlaceOrder
from ctenex.domain.engine.models import MAX_AMOUNT, ContractId
from ctenex.domain.enums import OrderSide, OrderType
from ctenex.domain.rules.place_order import (
    OrderValidationError,
    broken_place_order_rules,
    validate_place_order,
)
from ctenex.seed import DE_BL_MAR_25, UK_BL_MAR_25, UK_BL_Q2_25, build_contracts


@dataclass
class Rules:
    tick_size: Decimal
    contract_size: Decimal


contract = Rules(tick_size=Decimal("0.05"), contract_size=Decimal(5))


def make_command(**overrides) -> PlaceOrder:
    fields = {
        "contract_id": UK_BL_MAR_25,
        "trader_id": uuid4(),
        "side": OrderSide.BUY,
        "type": OrderType.LIMIT,
        "price": Decimal("100.05"),
        "quantity": Decimal(10),
        **overrides,
    }
    # A price of None leaves the field out, as a market order must
    if fields["price"] is None:
        del fields["price"]
    return TypeAdapter(PlaceOrder).validate_python(fields)


def test_valid_limit_order_passes():
    validate_place_order(make_command(), contract)


def test_market_order_needs_no_price():
    validate_place_order(make_command(type=OrderType.MARKET, price=None), contract)


def test_a_price_below_one_passes():
    validate_place_order(make_command(price=Decimal("0.05")), contract)


# The message is the 422's detail, so the client sees it
@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"quantity": Decimal(0)}, "Quantity must be positive"),
        ({"quantity": Decimal(-5)}, "Quantity must be positive"),
        (
            {"quantity": Decimal(7)},
            r"Quantity must be a multiple of the contract size \(5\)",
        ),
        ({"price": Decimal(0)}, "Price must be positive"),
        ({"price": Decimal("-0.05")}, "Price must be positive"),
        (
            {"price": Decimal("100.03")},
            r"Price must be a multiple of the tick size \(0.05\)",
        ),
    ],
)
def test_invalid_order_is_rejected(overrides: dict, message: str):
    with pytest.raises(OrderValidationError, match=f"^{message}$"):
        validate_place_order(make_command(**overrides), contract)


# Rules any two-decimal amount meets, so only the journal's bound decides
fine_grained = Rules(tick_size=Decimal("0.01"), contract_size=Decimal("0.01"))


def test_the_largest_amount_the_journal_stores_passes():
    validate_place_order(
        make_command(price=MAX_AMOUNT, quantity=MAX_AMOUNT),
        fine_grained,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity": Decimal("1000.00")},
        {"price": Decimal("1000.00")},
    ],
)
def test_an_amount_the_journal_cannot_store_is_rejected(overrides: dict):
    with pytest.raises(OrderValidationError, match="at most 999.99"):
        validate_place_order(make_command(**overrides), fine_grained)


def test_every_rule_broken_is_reported_in_the_rules_order():
    command = make_command(quantity=Decimal(7), price=Decimal("100.03"))

    assert broken_place_order_rules(command, contract) == (
        "Quantity must be a multiple of the contract size (5)",
        "Price must be a multiple of the tick size (0.05)",
    )
    with pytest.raises(OrderValidationError) as e:
        validate_place_order(command, contract)
    assert e.value.broken == broken_place_order_rules(command, contract)
    # The message a client sees: every rule, one after the other
    assert str(e.value) == (
        "Quantity must be a multiple of the contract size (5); "
        "Price must be a multiple of the tick size (0.05)"
    )


def test_a_market_order_is_not_checked_against_the_price_rules():
    command = make_command(type=OrderType.MARKET, price=None)

    assert broken_place_order_rules(command, contract) == ()


SEEDED = {
    c.contract_id: Rules(tick_size=c.tick_size, contract_size=c.contract_size)
    for c in build_contracts()
}


@pytest.mark.parametrize(
    "price, quantity, accepted",
    [
        # 100.01 is a tick of the UK contracts but not of the German one (0.05)
        ("100.01", "5", {UK_BL_MAR_25, UK_BL_Q2_25}),
        # 3 is a multiple of the March contracts' size (1) but not of the Q2 one (5)
        ("100.05", "3", {UK_BL_MAR_25, DE_BL_MAR_25}),
    ],
)
def test_an_order_is_checked_against_the_rules_of_its_own_contract(
    price: str,
    quantity: str,
    accepted: set[ContractId],
):
    for code, seeded in SEEDED.items():
        request = make_command(
            contract_id=code,
            price=Decimal(price),
            quantity=Decimal(quantity),
        )
        if code in accepted:
            validate_place_order(request, seeded)
        else:
            with pytest.raises(OrderValidationError):
                validate_place_order(request, seeded)
