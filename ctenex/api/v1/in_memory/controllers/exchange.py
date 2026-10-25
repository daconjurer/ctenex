from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from ctenex.api.v1.dependencies import validated_order
from ctenex.domain.contracts import ContractCode
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.schemas import OrderAddRequest, OrderAddResponse
from ctenex.domain.order_book.trade.schemas import TradeResponse

router = APIRouter(tags=["exchange"])


@router.post("/orders")
async def place_order(
    request: Request,
    body: Annotated[OrderAddRequest, Depends(validated_order)],
) -> OrderAddResponse:
    order = Order(**body.model_dump())

    placed_order, trades, _ = await request.app.state.dispatcher.submit(order)
    return OrderAddResponse(
        **body.model_dump(),
        id=placed_order.id,
        status=placed_order.status,
        remaining_quantity=placed_order.remaining_quantity,
        trades=[TradeResponse(**trade.model_dump()) for trade in trades],
    )


@router.get("/orders")
async def get_order(
    request: Request,
    contract_id: ContractCode,
) -> list[Order]:
    orders: list[Order] = request.app.state.matching_engine.get_orders(contract_id)
    return orders


@router.get("/orders/{order_id}")
async def get_order_by_id(request: Request, order_id: UUID) -> Order:
    order = request.app.state.matching_engine.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.delete("/orders/{order_id}")
async def cancel_order(request: Request, order_id: UUID) -> Order:
    order = await request.app.state.dispatcher.cancel(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.get("/trades")
async def get_trades(request: Request, order_id: UUID) -> list[TradeResponse]:
    trades = request.app.state.matching_engine.get_trades_by_order(order_id)
    return [TradeResponse(**trade.model_dump()) for trade in trades]
