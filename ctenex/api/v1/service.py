from dataclasses import asdict
from uuid import UUID

from ctenex.api.v1.schemas.contract import ContractGetResponse
from ctenex.api.v1.schemas.order import (
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.api.v1.schemas.trade import TradeResponse
from ctenex.core.data_access.filter_sort import SortParams
from ctenex.domain.commands import CancelOrder, PlaceOrder
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.models import ContractId
from ctenex.domain.enums import OrderSide
from ctenex.domain.exceptions import CoreException
from ctenex.domain.outcomes import OrderNotLive
from ctenex.domain.persistence.reader import (
    ContractReader,
    OrderFilter,
    OrderReader,
    TradeFilterParams,
    TradeReader,
)


class OrderNotCancellableError(CoreException): ...


class OrderNotFoundError(CoreException): ...


def _order_response(order: object) -> OrderGetResponse:
    """The response for an order, from anything that has its fields: the engine's
    order after a cancel, or its stored row for a read."""
    return OrderGetResponse.model_validate(order, from_attributes=True)


class ExchangeService:
    """What the exchange API does with orders.

    Writes go through the dispatcher, reads come from Postgres. The controllers only
    translate HTTP into these calls.
    """

    def __init__(
        self,
        dispatcher: Dispatcher,
        orders: OrderReader,
        trades: TradeReader,
        contracts: ContractReader,
    ):
        self.dispatcher = dispatcher
        self.orders = orders
        self.trades = trades
        self.contracts = contracts

    async def place_order(self, command: PlaceOrder) -> OrderAddResponse:
        outcome = await self.dispatcher.submit(command)
        placed = outcome.order
        return OrderAddResponse(
            **asdict(command),
            id=placed.id,
            status=placed.status,
            remaining_quantity=placed.remaining_quantity,
            cancel_reason=placed.cancel_reason,
            trades=[
                TradeResponse.model_validate(trade, from_attributes=True)
                for trade in outcome.trades
            ],
        )

    async def cancel_order(self, command: CancelOrder) -> OrderGetResponse:
        outcome = await self.dispatcher.cancel(command)
        if isinstance(outcome, OrderNotLive):
            # Only live orders are in the book; Postgres tells unknown from finished
            stored = await self._stored(command.contract_id, command.order_id)
            if stored is None:
                raise OrderNotFoundError("Order not found")
            raise OrderNotCancellableError(
                f"Order {command.order_id} is {stored.status.value} and cannot be cancelled",
            )
        return _order_response(outcome.order)

    async def get_orders(
        self,
        filter: OrderFilter,
        sort: SortParams | None,
        limit: int,
        page: int,
    ) -> list[OrderGetResponse]:
        rows = await self.orders.get_many(
            filter=filter,
            page=page,
            limit=limit,
            sort=sort,
        )
        return [_order_response(row) for row in rows]

    async def get_order(
        self,
        contract_id: ContractId,
        order_id: UUID,
    ) -> OrderGetResponse:
        order = await self._stored(contract_id, order_id)
        if order is None:
            raise OrderNotFoundError("Order not found")
        return order

    async def get_trades(
        self,
        contract_id: ContractId,
        order_id: UUID,
    ) -> list[TradeResponse]:
        order = await self._stored(contract_id, order_id)
        if order is None:
            raise OrderNotFoundError("Order not found")
        if order.side == OrderSide.BUY:
            filter = TradeFilterParams(contract_id=contract_id, buy_order_id=order_id)
        else:
            filter = TradeFilterParams(contract_id=contract_id, sell_order_id=order_id)
        trades = await self.trades.get_many(filter=filter)
        return [
            TradeResponse.model_validate(trade, from_attributes=True)
            for trade in trades
        ]

    async def _stored(
        self,
        contract_id: ContractId,
        order_id: UUID,
    ) -> OrderGetResponse | None:
        """The stored order with this id, if it belongs to this contract.

        Ids are UUIDs, unique across contracts, so the id finds the row and the
        contract only has to match; VS-587 makes the key (contract_id, id).
        """
        row = await self.orders.get(order_id)
        if row is None or row.contract_id != contract_id:
            return None
        return _order_response(row)

    async def get_contracts(self, limit: int, page: int) -> list[ContractGetResponse]:
        contracts = await self.contracts.get_many(limit=limit, page=page)
        return [
            ContractGetResponse.model_validate(contract, from_attributes=True)
            for contract in contracts
        ]
