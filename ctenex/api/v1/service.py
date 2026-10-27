from uuid import UUID

from ctenex.core.db.async_session import AsyncSessionStream
from ctenex.core.db.utils import get_entity_values
from ctenex.core.utils.filter_sort import SortParams
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.entities import OrderSide
from ctenex.domain.exceptions import OrderNotCancellableError, OrderNotFoundError
from ctenex.domain.order_book.model import OrderBook
from ctenex.domain.order_book.order.model import Order
from ctenex.domain.order_book.order.reader import OrderFilter
from ctenex.domain.order_book.order.schemas import (
    OrderAddRequest,
    OrderAddResponse,
    OrderGetResponse,
)
from ctenex.domain.order_book.trade.filter_params import TradeFilterParams
from ctenex.domain.order_book.trade.reader import TradesReader
from ctenex.domain.order_book.trade.schemas import TradeResponse


def _order_response(order: Order) -> OrderGetResponse:
    return OrderGetResponse(**order.model_dump(exclude_none=True))


class ExchangeService:
    """What the stateless API does with orders.

    Writes go through the dispatcher, reads come from Postgres. The controllers only
    translate HTTP into these calls.
    """

    def __init__(self, dispatcher: Dispatcher, orders: OrderBook, trades: TradesReader):
        self.dispatcher = dispatcher
        self.orders = orders
        self.trades = trades

    async def place_order(self, body: OrderAddRequest) -> OrderAddResponse:
        placed, trades, _ = await self.dispatcher.submit(Order(**body.model_dump()))
        return OrderAddResponse(
            **body.model_dump(),
            id=placed.id,
            status=placed.status,
            remaining_quantity=placed.remaining_quantity,
            trades=[TradeResponse(**trade.model_dump()) for trade in trades],
        )

    async def cancel_order(self, order_id: UUID) -> OrderGetResponse:
        order = await self.dispatcher.cancel(order_id)
        if order is None:
            # Only live orders are in the book; Postgres tells unknown from finished
            stored = await self.orders.get_order(order_id)
            if stored is None:
                raise OrderNotFoundError("Order not found")
            raise OrderNotCancellableError(
                f"Order {order_id} is {stored.status} and cannot be cancelled"
            )
        return _order_response(order)

    async def get_orders(
        self, filter: OrderFilter, sort: SortParams, limit: int, page: int
    ) -> list[OrderGetResponse]:
        orders = await self.orders.get_orders(
            filter=filter, page=page, limit=limit, sort=sort
        )
        return [_order_response(order) for order in orders]

    async def get_order(self, order_id: UUID) -> OrderGetResponse:
        order = await self.orders.get_order(order_id)
        if order is None:
            raise OrderNotFoundError("Order not found")
        return _order_response(order)

    async def get_trades(
        self, order_id: UUID, db: AsyncSessionStream
    ) -> list[TradeResponse]:
        order = await self.orders.get_order(order_id)
        if order is None:
            raise OrderNotFoundError("Order not found")
        if order.side == OrderSide.BUY:
            filter = TradeFilterParams(buy_order_id=order_id)
        else:
            filter = TradeFilterParams(sell_order_id=order_id)
        trades = await self.trades.get_many(db, filter=filter)
        return [TradeResponse(**get_entity_values(trade)) for trade in trades]
