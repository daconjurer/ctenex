from decimal import Decimal
from uuid import uuid4

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.entities import Order, OrderSide
from ctenex.domain.order_book.order.writer import orders_writer
from tests.fixtures.domain import limit_order


async def store_order(price: str = "100", side: OrderSide = OrderSide.BUY) -> Order:
    schema = limit_order(uuid4(), side, price)
    schema.remaining_quantity = schema.quantity
    entity = Order(**schema.model_dump())
    async with get_async_session() as session:
        await orders_writer.create(session, entity)
        await session.commit()
    return entity


def prices(orders: list[Order]) -> list[Decimal | None]:
    return [o.price for o in orders]
