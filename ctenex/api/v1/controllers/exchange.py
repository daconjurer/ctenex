from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from ctenex.api.middlewares.filter_sort import parse_sorting
from ctenex.api.v1.dependencies import get_exchange, validated_order
from ctenex.api.v1.schemas.contract import ContractGetResponse
from ctenex.api.v1.schemas.order import (
    OrderAddRequest,
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.api.v1.schemas.trade import TradeResponse
from ctenex.api.v1.service import ExchangeService
from ctenex.core.utils.filter_sort import SortParams
from ctenex.domain.persistence.reader import (
    OrderFilter,
    OrderSortOptions,
)

router = APIRouter(prefix="/v1", tags=["exchange"])

Exchange = Annotated[ExchangeService, Depends(get_exchange)]


@router.post("/orders")
async def place_order(
    body: Annotated[OrderAddRequest, Depends(validated_order)],
    exchange: Exchange,
) -> OrderAddResponse:
    return await exchange.place_order(body)


@router.get("/orders")
async def get_orders(
    filter: Annotated[OrderFilter, Depends()],
    sort: Annotated[SortParams, Depends(parse_sorting(OrderSortOptions))],
    exchange: Exchange,
    limit: int = 10,
    page: int = 1,
) -> list[OrderGetResponse]:
    return await exchange.get_orders(filter, sort, limit, page)


@router.get("/orders/{order_id}")
async def get_order(order_id: UUID, exchange: Exchange) -> OrderGetResponse:
    return await exchange.get_order(order_id)


@router.delete("/orders/{order_id}")
async def cancel_order(order_id: UUID, exchange: Exchange) -> OrderGetResponse:
    return await exchange.cancel_order(order_id)


@router.get("/trades")
async def get_trades(order_id: UUID, exchange: Exchange) -> list[TradeResponse]:
    return await exchange.get_trades(order_id)


@router.get("/supported-contracts")
async def get_supported_contracts(
    exchange: Exchange,
    limit: int = 10,
    page: int = 1,
) -> list[ContractGetResponse]:
    return await exchange.get_contracts(limit, page)
