from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from ctenex.api.v1.dependencies import get_exchange, validated_order
from ctenex.api.v1.schemas.contract import ContractGetResponse
from ctenex.api.v1.schemas.list_query import ListQuery, PageQuery, SortQuery
from ctenex.api.v1.schemas.order import (
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.api.v1.schemas.trade import TradeResponse
from ctenex.api.v1.service import ExchangeService
from ctenex.domain.commands import CancelOrder, PlaceOrder
from ctenex.domain.engine.models import ContractId
from ctenex.domain.persistence.reader import (
    OrderFilter,
    OrderSortOptions,
)

router = APIRouter(prefix="/v1", tags=["exchange"])


class OrderListQuery(
    ListQuery,
    OrderFilter,
    SortQuery[OrderSortOptions],
    PageQuery,
): ...


class ContractListQuery(ListQuery, PageQuery): ...


Exchange = Annotated[ExchangeService, Depends(get_exchange)]


@router.post("/orders")
async def place_order(
    command: Annotated[PlaceOrder, Depends(validated_order)],
    exchange: Exchange,
) -> OrderAddResponse:
    return await exchange.place_order(command)


@router.get("/orders")
async def get_orders(
    query: Annotated[OrderListQuery, Query()],
    exchange: Exchange,
) -> list[OrderGetResponse]:
    return await exchange.get_orders(
        query.part(OrderFilter),
        query.sort_params(),
        query.limit,
        query.page,
    )


@router.get("/contracts/{contract_id}/orders/{order_id}")
async def get_order(
    contract_id: ContractId,
    order_id: UUID,
    exchange: Exchange,
) -> OrderGetResponse:
    return await exchange.get_order(contract_id, order_id)


@router.delete("/contracts/{contract_id}/orders/{order_id}")
async def cancel_order(
    contract_id: ContractId,
    order_id: UUID,
    exchange: Exchange,
) -> OrderGetResponse:
    return await exchange.cancel_order(
        CancelOrder(contract_id=contract_id, order_id=order_id),
    )


@router.get("/trades")
async def get_trades(
    contract_id: ContractId,
    order_id: UUID,
    exchange: Exchange,
) -> list[TradeResponse]:
    return await exchange.get_trades(contract_id, order_id)


@router.get("/supported-contracts")
async def get_supported_contracts(
    query: Annotated[ContractListQuery, Query()],
    exchange: Exchange,
) -> list[ContractGetResponse]:
    return await exchange.get_contracts(query.limit, query.page)
