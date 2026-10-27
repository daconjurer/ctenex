from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import field_validator

from ctenex.core.data_access.reader import GenericReader
from ctenex.core.db.async_session import AsyncSessionStream, get_async_session
from ctenex.core.db.utils import get_entity_values
from ctenex.core.utils.filter_sort import BaseFilterParams, SortOptions, SortParams
from ctenex.domain.engine.models import Order as OrderSchema
from ctenex.domain.enums import OrderSide, OrderStatus, OrderType
from ctenex.domain.persistence.tables import ContractRow, OrderRow, TradeRow


class OrderFilterParams(BaseFilterParams):
    """Filter parameters for orders."""

    contract_id: str | None = None
    trader_id: UUID | None = None
    side: OrderSide | None = None
    type: OrderType | None = None
    status: OrderStatus | None = None
    price: Decimal | None = None
    quantity: Decimal | None = None
    placed_at_or_after: datetime | None = None
    placed_before: datetime | None = None

    @field_validator("placed_before")
    def validate_placed_before(cls, v, values):
        placed_at_or_after = values.data.get("placed_at_or_after")

        if placed_at_or_after and v and placed_at_or_after >= v:
            raise ValueError("Placed before must be after placed at or after")
        return v


class TradeFilterParams(BaseFilterParams):
    """Filter parameters for orders."""

    contract_id: str | None = None
    price: Decimal | None = None
    quantity: Decimal | None = None
    buy_order_id: UUID | None = None
    sell_order_id: UUID | None = None


class OrderFilter(OrderFilterParams):
    """Filter parameters for Book orders."""


class OrdersReader(GenericReader[OrderRow]):
    """Reader for Book orders."""

    model = OrderRow


orders_reader = OrdersReader()


class TradeFilter(TradeFilterParams):
    """Filter parameters for Book trades."""


class TradesReader(GenericReader[TradeRow]):
    """Reader for Book trades."""

    model = TradeRow


trades_reader = TradesReader()


class ContractsReader(GenericReader[ContractRow]):
    """Reader for Book contracts."""

    model = ContractRow


contracts_reader = ContractsReader()


class OrderSortOptions(SortOptions):
    placed_at = "placed_at"


class OrderReader:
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


order_book = OrderReader()
