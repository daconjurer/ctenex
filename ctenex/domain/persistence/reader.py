from collections.abc import AsyncIterator
from dataclasses import fields
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import ValidationInfo, field_validator
from sqlalchemy import ColumnElement, func, select

from ctenex.core.data_access.filter_sort import (
    BaseFilterParams,
    SortOptions,
)
from ctenex.core.data_access.reader import GenericReader
from ctenex.domain.engine.models import (
    ContractId,
    LastSequences,
    LimitOrder,
    OrderId,
)
from ctenex.domain.enums import (
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
)
from ctenex.domain.persistence.tables import ContractRow, OrderRow, TradeRow

LIVE_ORDERS_BATCH = 10_000


def _order_columns() -> list[ColumnElement[Any]]:
    """The columns a resting order is built from; the audit columns stay in Postgres."""
    return [OrderRow.__table__.c[f.name] for f in fields(LimitOrder)]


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
    def validate_placed_before(cls, v: datetime | None, info: ValidationInfo):
        placed_at_or_after = info.data.get("placed_at_or_after")

        if placed_at_or_after and v and placed_at_or_after >= v:
            raise ValueError("Placed before must be after placed at or after")
        return v


class TradeFilterParams(BaseFilterParams):
    """Filter parameters for orders."""

    contract_id: str | None = None
    price: Decimal | None = None
    quantity: Decimal | None = None
    buy_order_id: OrderId | None = None
    sell_order_id: OrderId | None = None


class OrderFilter(OrderFilterParams):
    """Filter parameters for Book orders."""


class TradeFilter(TradeFilterParams):
    """Filter parameters for Book trades."""


class OrderSortOptions(SortOptions):
    placed_at = "placed_at"


class OrderReader(GenericReader[OrderRow, tuple[str, OrderId]]):
    """Reads stored orders; writes go through the dispatcher."""

    model = OrderRow

    async def last_sequences(self) -> LastSequences:
        """Each contract's highest order id, over every stored order.

        Filled, cancelled and soft-deleted orders count too: their ids were taken, so
        the next cycle must be numbered after them.
        """
        statement = select(OrderRow.contract_id, func.max(OrderRow.id)).group_by(
            OrderRow.contract_id,
        )
        async with self.db() as session:
            rows = (await session.execute(statement)).all()
        return {ContractId(contract): last for contract, last in rows}

    async def stream_live_orders(self) -> AsyncIterator[LimitOrder]:
        """Every open and partially filled order, of every contract, in time priority.

        Streamed in batches of plain columns rather than loaded as ORM rows, so the
        peak memory of a rebuild stays close to the size of the books themselves.
        """
        statement = (
            select(*_order_columns())
            .where(OrderRow.status.in_(list(OpenOrderStatus)))
            .where(OrderRow.is_deleted.is_(False))
            .order_by(OrderRow.placed_at, OrderRow.id)
            # Batch size only bounds memory
            .execution_options(yield_per=LIVE_ORDERS_BATCH)  # pragma: no mutate
        )
        async with self.db() as session:
            result = await session.stream(statement)
            async for batch in result.mappings().partitions():
                for row in batch:
                    yield LimitOrder(**row)


class TradeReader(GenericReader[TradeRow, tuple[str, int, int]]):
    """Reads stored trades."""

    model = TradeRow


class ContractReader(GenericReader[ContractRow, tuple[UUID]]):
    """Reads the supported contracts."""

    model = ContractRow

    async def registry(self) -> dict[ContractId, ContractRow]:
        """Every supported contract, by id: the contracts the exchange serves."""
        # ponytail: first 1000 contracts, page through if the set ever grows
        contracts = await self.get_many(
            limit=1000,  # pragma: no mutate  (far more than are seeded)
        )
        return {ContractId(c.contract_id): c for c in contracts}
