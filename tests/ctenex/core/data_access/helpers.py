from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import update

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.enums import OrderSide
from ctenex.domain.persistence.reader import OrderReader
from ctenex.domain.persistence.tables import OrderRow
from tests.fixtures.domain import limit_order

orders_reader = OrderReader(get_async_session)


async def store_order(price: str = "100", side: OrderSide = OrderSide.BUY) -> OrderRow:
    schema = limit_order(uuid4(), side, price)
    schema.remaining_quantity = schema.quantity
    entity = OrderRow(**asdict(schema))
    async with get_async_session() as session:
        session.add(entity)
        await session.commit()
    return entity


def prices(orders: list[OrderRow]) -> list[Decimal | None]:
    return [o.price for o in orders]


async def soft_delete(entity: OrderRow) -> None:
    async with get_async_session() as session:
        await session.execute(
            update(OrderRow)
            .where(OrderRow.id == entity.id)
            .values(is_deleted=True, is_active=False, deleted_at=datetime.now(UTC)),
        )
        await session.commit()
