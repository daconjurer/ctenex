from uuid import UUID

from ctenex.core.db.async_session import AsyncSessionStream, get_async_session
from ctenex.core.db.utils import get_entity_values
from ctenex.core.utils.filter_sort import SortOptions, SortParams
from ctenex.domain.order_book.order.model import Order as OrderSchema
from ctenex.domain.order_book.order.reader import OrderFilter, orders_reader


class OrderSortOptions(SortOptions):
    placed_at = "placed_at"


class OrderBook:
    """Read side of the stored orders; writes go through the dispatcher."""

    orders_reader = orders_reader

    def __init__(
        self,
        db: AsyncSessionStream = get_async_session,
    ):
        self.db: AsyncSessionStream = db

    async def get_orders(
        self,
        filter: OrderFilter,
        limit: int = 10,
        page: int = 1,
        sort: SortParams | None = None,
    ) -> list[OrderSchema]:
        orders = await self.orders_reader.get_many(
            self.db,
            filter=filter,
            limit=limit,
            page=page,
            sort=sort,
        )
        return [OrderSchema(**get_entity_values(order)) for order in orders]

    async def get_order(
        self,
        order_id: UUID,
    ) -> OrderSchema | None:
        order = await self.orders_reader.get(self.db, order_id)
        if order is None:
            return None

        return OrderSchema(**get_entity_values(order))


order_book = OrderBook()
