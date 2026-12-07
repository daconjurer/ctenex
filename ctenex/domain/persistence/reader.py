from collections.abc import AsyncIterator
from dataclasses import fields
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import ValidationInfo, field_validator
from sqlalchemy import ColumnElement, RowMapping, func, select

from ctenex.core.data_access.filter_sort import (
    BaseFilterParams,
    SortOptions,
)
from ctenex.core.data_access.reader import GenericReader
from ctenex.core.db.async_session import AsyncSessionStream
from ctenex.domain.commands import (
    CancelOrder,
    Cycle,
    JournaledCommand,
    PlaceLimitOrder,
    PlaceMarketOrder,
)
from ctenex.domain.engine.models import (
    ContractId,
    LastCycle,
    LastCycles,
    LimitOrder,
    OrderId,
)
from ctenex.domain.enums import (
    CommandKind,
    OpenOrderStatus,
    OrderSide,
    OrderStatus,
    OrderType,
)
from ctenex.domain.persistence.tables import (
    CommandRow,
    ContractRow,
    OrderRow,
    TradeRow,
)

LIVE_ORDERS_BATCH = 10_000
COMMANDS_BATCH = 10_000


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


# A journal row's command class, by its kind and, for a place, its order type, and
# the columns it is built from; the schema keeps every other column empty
_PLACE_FIELDS = ("contract_id", "trader_id", "side", "quantity")
_COMMANDS: dict[
    tuple[str, str | None],
    tuple[type[JournaledCommand], tuple[str, ...]],
] = {
    (CommandKind.CANCEL, None): (CancelOrder, ("contract_id", "order_id")),
    (CommandKind.PLACE, OrderType.LIMIT): (PlaceLimitOrder, (*_PLACE_FIELDS, "price")),
    (CommandKind.PLACE, OrderType.MARKET): (PlaceMarketOrder, _PLACE_FIELDS),
}


def _cycle(row: RowMapping) -> Cycle[JournaledCommand]:
    """A journal row back as the cycle it stored, its command validated again."""
    command, names = _COMMANDS[row["kind"], row["type"]]
    return Cycle(
        command=command(**{name: row[name] for name in names}),
        sequence=row["sequence"],
        at=row["at"],
        engine_version=row["engine_version"],
    )


class CommandReader:
    """Reads the command journal; the writer appends to it, in each cycle.

    Journal rows are never deleted, softly or otherwise, so this reads them as they are
    rather than through `GenericReader`, which skips soft-deleted rows.
    """

    def __init__(self, db: AsyncSessionStream):
        self.db = db

    async def last_cycles(self) -> LastCycles:
        """How far each contract's journal reached: its highest sequence, latest time.

        Every stored order was journaled with its command, filled and cancelled ones
        too, and so was every cancel, so the next cycle numbered after the highest
        sequence repeats no id.
        """
        statement = select(
            CommandRow.contract_id,
            func.max(CommandRow.sequence),
            func.max(CommandRow.at),
        ).group_by(CommandRow.contract_id)
        async with self.db() as session:
            rows = (await session.execute(statement)).all()
        return {
            ContractId(contract): LastCycle(sequence, at)
            for contract, sequence, at in rows
        }

    async def gaps(self) -> dict[ContractId, int]:
        """Each contract whose journal skips sequences, with how many it skips.

        A cycle's command commits with its outcome, a refused command takes no number
        and a failed cycle's number is given again, so a contract's journal runs 1 to
        its highest sequence: a skipped number is a lost command.
        """
        missing = func.max(CommandRow.sequence) - func.count()
        statement = (
            select(CommandRow.contract_id, missing)
            .group_by(CommandRow.contract_id)
            .having(missing > 0)
        )
        async with self.db() as session:
            rows = (await session.execute(statement)).all()
        return {ContractId(contract): skipped for contract, skipped in rows}

    async def stream_cycles(
        self,
        contract: ContractId,
    ) -> AsyncIterator[Cycle[JournaledCommand]]:
        """A contract's journaled cycles in sequence, the order they ran in."""
        statement = (
            select(CommandRow.__table__)
            .where(CommandRow.contract_id == contract)
            .order_by(CommandRow.sequence)
            # Batch size only bounds memory
            .execution_options(yield_per=COMMANDS_BATCH)  # pragma: no mutate
        )
        async with self.db() as session:
            result = await session.stream(statement)
            async for batch in result.mappings().partitions():
                for row in batch:
                    yield _cycle(row)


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
