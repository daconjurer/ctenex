from dataclasses import asdict
from typing import Callable

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ctenex.domain.engine.models import ContractId, Order
from ctenex.domain.engine.result import AddOrderResult
from ctenex.domain.persistence.tables import OrderRow as OrderEntity
from ctenex.domain.persistence.tables import TradeRow as TradeEntity


class PostgresPersistence:
    """Writes the outcome of an engine operation to Postgres in one transaction.

    The engine has already decided; this only records it. Either every row of a match
    cycle lands or none does, so Postgres never holds a trade without its orders or
    an order update without its trade. Plugs into the dispatcher as `persist` and
    `persist_cancel`.

    `sessions` gives each contract's sessions: in the app, those on the connection
    holding the contract's ownership lock, so a write commits only while it is held.
    """

    def __init__(
        self,
        sessions: Callable[[ContractId], async_sessionmaker[AsyncSession]],
    ):
        self._sessions = sessions

    async def save(self, result: AddOrderResult) -> None:
        async with self._sessions(result.order.contract_id).begin() as session:
            # Postgres stamps created_at and updated_at
            session.add(OrderEntity(**asdict(result.order)))
            # Trades reference the incoming order, so it goes in first
            await session.flush()
            for resting in result.resting:
                await self._update(session, resting)
            session.add_all(TradeEntity(**t.model_dump()) for t in result.trades)

    async def save_cancel(self, order: Order) -> None:
        async with self._sessions(order.contract_id).begin() as session:
            await self._update(session, order)

    @staticmethod
    async def _update(session: AsyncSession, order: Order) -> None:
        await session.execute(
            update(OrderEntity)
            .where(OrderEntity.id == order.id)
            .values(
                remaining_quantity=order.remaining_quantity,
                status=order.status,
                cancel_reason=order.cancel_reason,
                updated_at=func.now(),
            ),
        )
