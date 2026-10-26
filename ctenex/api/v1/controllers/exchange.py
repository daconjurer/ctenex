from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from ctenex.api.middlewares.filter_sort import parse_sorting
from ctenex.api.v1.dependencies import validated_order
from ctenex.core.db.async_session import AsyncSessionStream, db
from ctenex.core.db.utils import get_entity_values
from ctenex.core.utils.filter_sort import SortParams
from ctenex.domain.entities import OrderSide
from ctenex.domain.exceptions import OrderNotCancellableError
from ctenex.domain.order_book.contract.reader import contracts_reader
from ctenex.domain.order_book.contract.schemas import ContractGetResponse
from ctenex.domain.order_book.model import OrderSortOptions, order_book
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.reader import OrderFilter
from ctenex.domain.order_book.order.schemas import (
    OrderAddRequest,
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.domain.order_book.trade.filter_params import TradeFilterParams
from ctenex.domain.order_book.trade.reader import trades_reader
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
async def get_orders(
    filter: Annotated[OrderFilter, Depends()],
    sort: Annotated[SortParams, Depends(parse_sorting(OrderSortOptions))],
    limit: int = 10,
    page: int = 1,
) -> list[OrderGetResponse]:
    orders: list[Order] = await order_book.get_orders(
        filter=filter,
        page=page,
        limit=limit,
        sort=sort,
    )
    return [OrderGetResponse(**order.model_dump(exclude_none=True)) for order in orders]


@router.get("/orders/{order_id}")
async def get_order(order_id: UUID) -> OrderGetResponse:
    order = await order_book.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return OrderGetResponse(**order.model_dump(exclude_none=True))


@router.delete("/orders/{order_id}")
async def cancel_order(request: Request, order_id: UUID) -> OrderGetResponse:
    order = await request.app.state.dispatcher.cancel(order_id)
    if order is None:
        # Only live orders are in the book; Postgres tells unknown from finished
        stored = await order_book.get_order(order_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="Order not found")
        raise OrderNotCancellableError(
            f"Order {order_id} is {stored.status} and cannot be cancelled"
        )
    return OrderGetResponse(**order.model_dump(exclude_none=True))


@router.get("/trades")
async def get_trades(
    order_id: UUID,
    db: AsyncSessionStream = Depends(db),
) -> list[TradeResponse]:
    order = await order_book.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.side == OrderSide.BUY:
        filter = TradeFilterParams(buy_order_id=order_id)
    else:
        filter = TradeFilterParams(sell_order_id=order_id)
    trades = await trades_reader.get_many(db, filter=filter)
    return [TradeResponse(**get_entity_values(trade)) for trade in trades]


@router.get("/supported-contracts")
async def get_supported_contracts(
    limit: int = 10,
    page: int = 1,
    db: AsyncSessionStream = Depends(db),
) -> list[ContractGetResponse]:
    contracts = await contracts_reader.get_many(
        db=db,
        limit=limit,
        page=page,
    )
    return [
        ContractGetResponse(**get_entity_values(contract)) for contract in contracts
    ]
