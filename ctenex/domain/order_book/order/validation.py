from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import Contract, OrderType
from ctenex.domain.exceptions import CoreException
from ctenex.domain.order_book.order.schemas import OrderAddRequest


class OrderValidationError(CoreException): ...


def validate_order_request(request: OrderAddRequest) -> None:
    """Rules that need no contract metadata (also the only ones the in-memory API can check)."""
    if request.contract_id not in set(ContractCode):
        raise OrderValidationError(f"Unknown contract: {request.contract_id}")

    if request.quantity <= 0:
        raise OrderValidationError("Quantity must be positive")

    if request.type == OrderType.LIMIT:
        if request.price is None:
            raise OrderValidationError("Limit orders require a price")
        if request.price <= 0:
            raise OrderValidationError("Price must be positive")


def validate_order(request: OrderAddRequest, contract: Contract | None) -> None:
    """Validate an order against its contract (`None` means the contract is unknown)."""
    validate_order_request(request)

    if contract is None:
        raise OrderValidationError(f"Unknown contract: {request.contract_id}")

    if request.quantity % contract.contract_size != 0:
        raise OrderValidationError(
            f"Quantity must be a multiple of the contract size ({contract.contract_size})"
        )

    if request.type == OrderType.LIMIT:
        assert request.price is not None
        if request.price % contract.tick_size != 0:
            raise OrderValidationError(
                f"Price must be a multiple of the tick size ({contract.tick_size})"
            )
