from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request

from ctenex.api.middlewares.filter_sort import parse_sorting
from ctenex.core.db.async_session import AsyncSessionStream, db
from ctenex.core.db.utils import get_entity_values
from ctenex.core.utils.filter_sort import SortParams
from ctenex.domain.matching_engine.model import matching_engine
from ctenex.domain.order_book.contract.filter_params import ContractFilterParams
from ctenex.domain.order_book.contract.reader import contracts_reader
from ctenex.domain.order_book.contract.schemas import ContractGetResponse
from ctenex.domain.order_book.model import OrderSortOptions
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.reader import OrderFilter
from ctenex.domain.order_book.order.schemas import (
    OrderAddRequest,
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.domain.order_book.order.validation import validate_order
from ctenex.domain.order_book.trade.schemas import TradeResponse

router = APIRouter(tags=["exchange"])


async def validated_order(
    request: Request,
    body: Annotated[OrderAddRequest, Body()],
    db: AsyncSessionStream = Depends(db),
) -> OrderAddRequest:
    contracts = request.app.state.contracts
    contract = contracts.get(body.contract_id)
    if contract is None:
        # Cache miss. Unknown ids are not cached, and contracts are read on first
        # use (not at startup) so seeding after boot works.
        # ponytail: never refreshed, restart to pick up changed contract terms;
        # add a TTL if contracts become editable at runtime.
        contract = await contracts_reader.get_by(
            db=db,
            filter=ContractFilterParams(contract_id=body.contract_id),
        )
        if contract is not None:
            contracts[body.contract_id] = contract
    validate_order(body, contract)
    return body


@router.post("/orders")
async def place_order(
    body: Annotated[OrderAddRequest, Depends(validated_order)],
) -> OrderAddResponse:
    order = Order(**body.model_dump())

    placed_order, trades = await matching_engine.add_order(order)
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
    orders: list[Order] = await matching_engine.get_orders(
        filter=filter,
        page=page,
        limit=limit,
        sort=sort,
    )
    return [OrderGetResponse(**order.model_dump(exclude_none=True)) for order in orders]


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
