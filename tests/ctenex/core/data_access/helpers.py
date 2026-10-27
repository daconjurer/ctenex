from decimal import Decimal
from uuid import uuid4

from ctenex.core.data_access.writer import GenericWriter
from ctenex.core.db.async_session import get_async_session
from ctenex.domain.enums import OrderSide
from ctenex.domain.persistence.reader import OrderReader
from ctenex.domain.persistence.tables import OrderRow
from tests.fixtures.domain import limit_order


class OrdersWriter(GenericWriter[OrderRow]):
    """Exercises the generic writer; production writes go through the dispatcher."""

    model = OrderRow


orders_writer = OrdersWriter()
orders_reader = OrderReader(get_async_session)


async def store_order(price: str = "100", side: OrderSide = OrderSide.BUY) -> OrderRow:
    schema = limit_order(uuid4(), side, price)
    schema.remaining_quantity = schema.quantity
    entity = OrderRow(**schema.model_dump())
    async with get_async_session() as session:
        await orders_writer.create(session, entity)
        await session.commit()
    return entity


def prices(orders: list[OrderRow]) -> list[Decimal | None]:
    return [o.price for o in orders]
