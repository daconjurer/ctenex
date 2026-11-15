"""The rules an order must meet against its contract before the exchange acts on it.

Domain rules, whoever sends the command: the API calls them on its request bodies and
answers a broken rule with a 422.
"""

from decimal import Decimal
from typing import Protocol

from ctenex.domain.commands import PlaceLimitOrder, PlaceOrder
from ctenex.domain.engine.models import MAX_AMOUNT
from ctenex.domain.exceptions import CoreException


class OrderValidationError(CoreException): ...


class ContractRules(Protocol):
    """The part of a contract that orders are checked against."""

    @property
    def tick_size(self) -> Decimal: ...

    @property
    def contract_size(self) -> Decimal: ...


def validate_order(command: PlaceOrder, contract: ContractRules | None) -> None:
    """Validate an order against its contract (`None` means the contract is unknown)."""
    if contract is None:
        raise OrderValidationError(f"Unknown contract: {command.contract_id}")

    if command.quantity <= 0:
        raise OrderValidationError("Quantity must be positive")

    # Matching runs before the journal write, so an order the journal cannot store
    # would trade in memory and then halt its contract
    if command.quantity > MAX_AMOUNT:
        raise OrderValidationError(f"Quantity must be at most {MAX_AMOUNT}")

    if command.quantity % contract.contract_size != 0:
        raise OrderValidationError(
            f"Quantity must be a multiple of the contract size ({contract.contract_size})",
        )

    # Only a limit order has a price; the command refuses one on a market order
    if isinstance(command, PlaceLimitOrder):
        if command.price > MAX_AMOUNT:
            raise OrderValidationError(f"Price must be at most {MAX_AMOUNT}")
        if command.price <= 0:
            raise OrderValidationError("Price must be positive")
        if command.price % contract.tick_size != 0:
            raise OrderValidationError(
                f"Price must be a multiple of the tick size ({contract.tick_size})",
            )
