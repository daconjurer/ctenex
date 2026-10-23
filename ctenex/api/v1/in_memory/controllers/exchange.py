from typing import Annotated

from fastapi import APIRouter, Body, Request

from ctenex.domain.contracts import ContractCode
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.schemas import OrderAddRequest, OrderAddResponse
from ctenex.domain.order_book.order.validation import validate_order_request
from ctenex.domain.order_book.trade.schemas import TradeResponse

router = APIRouter(tags=["exchange"])


@router.post("/orders")
def place_order(
    request: Request,
    body: Annotated[OrderAddRequest, Body()],
) -> OrderAddResponse:
    # ponytail: no contract metadata in memory, so tick/lot rules are DB API only
    validate_order_request(body)
    order = Order(**body.model_dump())

    placed_order, trades = request.app.state.matching_engine.add_order(order)
    return OrderAddResponse(
        **body.model_dump(),
        id=placed_order.id,
        status=placed_order.status,
        remaining_quantity=placed_order.remaining_quantity,
        trades=[TradeResponse(**trade.model_dump()) for trade in trades],
    )


@router.get("/orders")
def get_order(
    request: Request,
    contract_id: ContractCode,
) -> list[Order]:
    orders: list[Order] = request.app.state.matching_engine.get_orders(contract_id)
    return orders
