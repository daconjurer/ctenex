from typing import Annotated

from fastapi import Body, Request

from ctenex.api.v1.service import ExchangeService
from ctenex.domain.commands import PlaceOrder
from ctenex.domain.rules.place_order import OrderValidationError, validate_place_order


def validated_order(
    request: Request,
    body: Annotated[PlaceOrder, Body()],
) -> PlaceOrder:
    """Reject orders that break the rules of their contract (a 422).

    The supported contracts are held in `app.state.contracts`, loaded at startup,
    so an unknown contract id never reaches the database.
    """
    contract = request.app.state.contracts.get(body.contract_id)
    if contract is None:
        # No contract, nothing to check the order against: refused before any rule
        raise OrderValidationError(f"Unknown contract: {body.contract_id}")
    validate_place_order(body, contract)
    return body


def get_exchange(request: Request) -> ExchangeService:
    """The exchange's operations, built once by the lifespan."""
    return request.app.state.exchange
