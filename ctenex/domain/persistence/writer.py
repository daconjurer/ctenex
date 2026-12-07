from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Any

from sqlalchemy import bindparam, func, insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ctenex.domain.commands import CancelOrder, Cycle, JournaledCommand, PlaceOrder
from ctenex.domain.engine.models import ContractId, Order
from ctenex.domain.enums import CommandKind
from ctenex.domain.outcomes import CancelOrderOutcome, PlaceOrderOutcome
from ctenex.domain.persistence.tables import CommandRow
from ctenex.domain.persistence.tables import OrderRow as OrderEntity
from ctenex.domain.persistence.tables import TradeRow as TradeEntity

# One statement for any number of orders, sent once with every order's values; the
# parameter names differ from the columns', which SQLAlchemy requires
_UPDATE_ORDERS = (
    update(OrderEntity)
    .where(OrderEntity.contract_id == bindparam("order_contract_id"))
    .where(OrderEntity.id == bindparam("order_id"))
    .values(
        remaining_quantity=bindparam("new_remaining_quantity"),
        status=bindparam("new_status"),
        cancel_reason=bindparam("new_cancel_reason"),
        updated_at=func.now(),
    )
)


def command_values(cycle: Cycle[JournaledCommand]) -> dict[str, Any]:
    """The command journal's row for `cycle`: the command's fields, numbered and timed."""
    command = cycle.command
    kind = CommandKind.CANCEL if isinstance(command, CancelOrder) else CommandKind.PLACE
    return {
        "kind": kind,
        "sequence": cycle.sequence,
        "at": cycle.at,
        "engine_version": cycle.engine_version,
        **asdict(command),
    }


class PostgresPersistence:
    """Journals a cycle, its command and its outcome, to Postgres in one transaction.

    The engine has already decided; this only records it. Either every row of a match
    cycle lands or none does, so Postgres never holds a command without its outcome,
    a trade without its orders or an order update without its trade. Plugs into the
    dispatcher as `persist` and `persist_cancel`.

    `sessions` gives each contract's sessions: in the app, those on the connection
    holding the contract's ownership lock, so a write commits only while it is held.
    """

    def __init__(
        self,
        sessions: Callable[[ContractId], async_sessionmaker[AsyncSession]],
    ):
        self._sessions = sessions

    async def save(self, cycle: Cycle[PlaceOrder], outcome: PlaceOrderOutcome) -> None:
        async with self._sessions(outcome.order.contract_id).begin() as session:
            # The order references its command, so the command goes in first
            await session.execute(insert(CommandRow), [command_values(cycle)])
            # Postgres stamps created_at and updated_at
            session.add(OrderEntity(**asdict(outcome.order)))
            # Trades reference the incoming order, so it goes in first
            await session.flush()
            if outcome.resting:
                await self._update(session, outcome.resting)
            session.add_all(TradeEntity(**asdict(t)) for t in outcome.trades)

    async def save_cancel(
        self,
        cycle: Cycle[CancelOrder],
        outcome: CancelOrderOutcome,
    ) -> None:
        async with self._sessions(outcome.order.contract_id).begin() as session:
            await session.execute(insert(CommandRow), [command_values(cycle)])
            await self._update(session, [outcome.order])

    @staticmethod
    async def _update(session: AsyncSession, orders: Sequence[Order]) -> None:
        """One round trip for all of a cycle's changed orders, however many it filled.

        Run on the session's connection: through the session, SQLAlchemy would take a
        list of parameters for its bulk update by primary key, which allows no WHERE.
        """
        connection = await session.connection()
        await connection.execute(
            _UPDATE_ORDERS,
            [
                {
                    "order_contract_id": order.contract_id,
                    "order_id": order.id,
                    "new_remaining_quantity": order.remaining_quantity,
                    "new_status": order.status,
                    "new_cancel_reason": order.cancel_reason,
                }
                for order in orders
            ],
        )
