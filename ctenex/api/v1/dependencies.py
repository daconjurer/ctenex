from typing import Annotated

from fastapi import Body, Request

from ctenex.api.v1.service import ExchangeService
from ctenex.domain.order_book.order.schemas import OrderAddRequest
from ctenex.domain.order_book.order.validation import validate_order


def validated_order(
    request: Request,
    body: Annotated[OrderAddRequest, Body()],
) -> OrderAddRequest:
    """Reject orders that break the rules of their contract (a 422).

    Both APIs hold their supported contracts in `app.state.contracts`, loaded at
    startup, so an unknown contract id never reaches the database.
    """
    validate_order(body, request.app.state.contracts.get(body.contract_id))
    return body


def get_exchange(request: Request) -> ExchangeService:
    """The stateless API's operations, built once by the lifespan."""
    return request.app.state.exchange
