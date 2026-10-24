from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request

from ctenex.domain.contracts import ContractCode
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.schemas import OrderAddRequest, OrderAddResponse
from ctenex.domain.order_book.order.validation import validate_order
from ctenex.domain.order_book.trade.schemas import TradeResponse

router = APIRouter(tags=["exchange"])


def validated_order(
    request: Request,
    body: Annotated[OrderAddRequest, Body()],
) -> OrderAddRequest:
    validate_order(body, request.app.state.contracts.get(body.contract_id))
    return body


@router.post("/orders")
def place_order(
    request: Request,
    body: Annotated[OrderAddRequest, Depends(validated_order)],
) -> OrderAddResponse:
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
