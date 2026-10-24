from uuid import uuid4

import pytest

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.entities import Order, OrderSide
from ctenex.domain.order_book.order.filter_params import OrderFilterParams
from ctenex.domain.order_book.order.reader import orders_reader
from ctenex.domain.order_book.order.writer import orders_writer
from tests.fixtures.db import (
    async_session,  # noqa F401
    engine,  # noqa F401
    setup_and_teardown_db,  # noqa F401
)
from tests.fixtures.domain import (
    limit_order,
    supported_contract_gb,  # noqa F401
)


@pytest.mark.usefixtures("supported_contract_gb")
class TestSoftDeleteFiltering:
    async def _store(self, *, deleted: bool) -> Order:
        schema = limit_order(uuid4(), OrderSide.BUY, "100")
        schema.remaining_quantity = schema.quantity
        entity = Order(**schema.model_dump())
        async with get_async_session() as session:
            await orders_writer.create(session, entity)
            await session.commit()
        if deleted:
            async with get_async_session() as session:
                await orders_writer.delete(session, entity)
                await session.commit()
        return entity

    async def test_get_excludes_soft_deleted(self):
        # Setup
        entity = await self._store(deleted=True)

        # Test
        found = await orders_reader.get(get_async_session, entity.id)

        # Validation
        assert found is None

    async def test_get_by_excludes_soft_deleted(self):
        # Setup
        entity = await self._store(deleted=True)

        # Test
        found = await orders_reader.get_by(
            get_async_session, OrderFilterParams(contract_id=entity.contract_id)
        )

        # Validation
        assert found is None

    async def test_get_many_excludes_soft_deleted(self):
        # Setup
        live = await self._store(deleted=False)
        await self._store(deleted=True)

        # Test
        found = await orders_reader.get_many(get_async_session)

        # Validation
        assert [o.id for o in found] == [live.id]

    async def test_include_deleted_opts_in(self):
        # Setup
        entity = await self._store(deleted=True)

        # Test
        by_id = await orders_reader.get(
            get_async_session, entity.id, include_deleted=True
        )
        by_filter = await orders_reader.get_by(
            get_async_session,
            OrderFilterParams(contract_id=entity.contract_id),
            include_deleted=True,
        )
        many = await orders_reader.get_many(get_async_session, include_deleted=True)

        # Validation
        assert by_id is not None and by_id.is_deleted
        assert by_filter is not None and by_filter.id == entity.id
        assert [o.id for o in many] == [entity.id]
