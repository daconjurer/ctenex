"""The rules a place command meets against its contract before the exchange acts on it.

A broken one is the sender's error: `validate_place_order` raises `OrderValidationError`
with every rule broken, for any caller to answer as a refused command.
"""

from decimal import Decimal
from typing import Protocol

from ctenex.domain.commands import PlaceLimitOrder, PlaceOrder
from ctenex.domain.engine.models import MAX_AMOUNT
from ctenex.domain.exceptions import CoreException
from ctenex.domain.rules import Rule, broken_rules


class OrderValidationError(CoreException):
    """A place command breaks rules of its contract: the sender's error."""

    def __init__(self, *broken: str):
        super().__init__("; ".join(broken))
        self.broken = broken


class ContractRules(Protocol):
    """The part of a contract that orders are checked against."""

    @property
    def tick_size(self) -> Decimal: ...

    @property
    def contract_size(self) -> Decimal: ...


def validate_place_order(command: PlaceOrder, contract: ContractRules) -> None:
    """Raise `OrderValidationError` with every rule `command` breaks against `contract`."""
    if broken := broken_place_order_rules(command, contract):
        raise OrderValidationError(*broken)


def broken_place_order_rules(
    command: PlaceOrder,
    contract: ContractRules,
) -> tuple[str, ...]:
    """What `command` breaks against `contract`; empty when it breaks nothing."""
    return broken_rules(_rules(contract), command)


def limit_only(rule: Rule[PlaceLimitOrder]) -> Rule[PlaceOrder]:
    """`rule` for limit orders; a market order, which has no price, passes it."""

    def for_limit_orders(command: PlaceOrder) -> str | None:
        return rule(command) if isinstance(command, PlaceLimitOrder) else None

    return for_limit_orders


def quantity_is_above_min(command: PlaceOrder) -> str | None:
    if command.quantity <= 0:
        return "Quantity must be positive"
    return None


def quantity_is_below_max(command: PlaceOrder) -> str | None:
    # Matching runs before the journal write, so an order the journal cannot store
    # would trade in memory and then halt its contract
    if command.quantity > MAX_AMOUNT:
        return f"Quantity must be at most {MAX_AMOUNT}"
    return None


def quantity_fits_contract_size(contract_size: Decimal) -> Rule[PlaceOrder]:
    def rule(command: PlaceOrder) -> str | None:
        if command.quantity % contract_size != 0:
            return f"Quantity must be a multiple of the contract size ({contract_size})"
        return None

    return rule


def price_is_below_max(command: PlaceLimitOrder) -> str | None:
    if command.price > MAX_AMOUNT:
        return f"Price must be at most {MAX_AMOUNT}"
    return None


def price_is_above_min(command: PlaceLimitOrder) -> str | None:
    # The contract's minimum price, 0 for every contract until prices can be negative
    if command.price <= 0:
        return "Price must be positive"
    return None


def price_fits_tick_size(tick_size: Decimal) -> Rule[PlaceLimitOrder]:
    def rule(command: PlaceLimitOrder) -> str | None:
        if command.price % tick_size != 0:
            return f"Price must be a multiple of the tick size ({tick_size})"
        return None

    return rule


def _rules(contract: ContractRules) -> tuple[Rule[PlaceOrder], ...]:
    # Only a limit order has a price; the command refuses one on a market order
    return (
        quantity_is_above_min,
        quantity_is_below_max,
        quantity_fits_contract_size(contract.contract_size),
        limit_only(price_is_below_max),
        limit_only(price_is_above_min),
        limit_only(price_fits_tick_size(contract.tick_size)),
    )
