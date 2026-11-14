from decimal import Decimal
from typing import Protocol

from ctenex.api.v1.schemas.order import LimitOrderRequest, OrderAddRequest
from ctenex.domain.engine.models import MAX_AMOUNT
from ctenex.domain.exceptions import CoreException


class OrderValidationError(CoreException): ...


class ContractRules(Protocol):
    """The part of a contract that orders are checked against."""

    @property
    def tick_size(self) -> Decimal: ...

    @property
    def contract_size(self) -> Decimal: ...


def validate_order(request: OrderAddRequest, contract: ContractRules | None) -> None:
    """Validate an order against its contract (`None` means the contract is unknown)."""
    if contract is None:
        raise OrderValidationError(f"Unknown contract: {request.contract_id}")

    if request.quantity <= 0:
        raise OrderValidationError("Quantity must be positive")

    # Matching runs before the journal write, so an order the journal cannot store
    # would trade in memory and then halt its contract
    if request.quantity > MAX_AMOUNT:
        raise OrderValidationError(f"Quantity must be at most {MAX_AMOUNT}")

    if request.quantity % contract.contract_size != 0:
        raise OrderValidationError(
            f"Quantity must be a multiple of the contract size ({contract.contract_size})",
        )

    # Only a limit order has a price; the schema refuses one on a market order
    if isinstance(request, LimitOrderRequest):
        if request.price > MAX_AMOUNT:
            raise OrderValidationError(f"Price must be at most {MAX_AMOUNT}")
        if request.price <= 0:
            raise OrderValidationError("Price must be positive")
        if request.price % contract.tick_size != 0:
            raise OrderValidationError(
                f"Price must be a multiple of the tick size ({contract.tick_size})",
            )
