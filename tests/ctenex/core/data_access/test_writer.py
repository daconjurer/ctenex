from decimal import Decimal

import pytest

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.entities import OpenOrderStatus
from ctenex.domain.order_book.order.reader import orders_reader
from ctenex.domain.order_book.order.writer import orders_writer
from tests.ctenex.core.data_access.helpers import store_order
from tests.fixtures.db import (
    async_session,  # noqa: F401
    engine,  # noqa: F401
    setup_and_teardown_db,  # noqa: F401
)
from tests.fixtures.domain import supported_contract_gb  # noqa: F401


@pytest.mark.usefixtures("supported_contract_gb")
class TestGenericWriter:
    async def test_create_persists_the_entity(self):
        # Test
        entity = await store_order("100")

        # Validation
        found = await orders_reader.get(get_async_session, entity.id)
        assert found is not None
        assert found.price == Decimal("100")

    async def test_update_writes_columns_and_leaves_other_rows(self):
        # Setup
        target = await store_order("100")
        other = await store_order("101")

        # Test
        target.remaining_quantity = Decimal("4")
        target.status = OpenOrderStatus.PARTIALLY_FILLED
        async with get_async_session() as session:
            await orders_writer.update(session, target)
            await session.commit()

        # Validation
        updated = await orders_reader.get(get_async_session, target.id)
        untouched = await orders_reader.get(get_async_session, other.id)
        assert updated is not None and untouched is not None
        assert updated.remaining_quantity == Decimal("4")
        assert updated.status == OpenOrderStatus.PARTIALLY_FILLED
        assert untouched.remaining_quantity == Decimal("10")
        assert untouched.status == OpenOrderStatus.OPEN

    async def test_delete_is_a_soft_delete(self):
        # Setup
        entity = await store_order()

        # Test
        async with get_async_session() as session:
            await orders_writer.delete(session, entity)
            await session.commit()

        # Validation
        assert await orders_reader.get(get_async_session, entity.id) is None
        row = await orders_reader.get(
            get_async_session, entity.id, include_deleted=True
        )
        assert row is not None
        assert row.is_deleted is True
        assert row.is_active is False
        assert row.deleted_at is not None
