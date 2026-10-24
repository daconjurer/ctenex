from decimal import Decimal
from uuid import uuid4

import pytest

from ctenex.core.db.async_session import get_async_session
from ctenex.core.utils.filter_sort import SortParams
from ctenex.domain.entities import Order, OrderSide
from ctenex.domain.exceptions import CoreException
from ctenex.domain.order_book.order.filter_params import OrderFilterParams
from ctenex.domain.order_book.order.reader import orders_reader
from ctenex.domain.order_book.order.writer import orders_writer
from tests.ctenex.core.data_access.helpers import prices, store_order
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


@pytest.mark.usefixtures("supported_contract_gb")
class TestGenericReader:
    async def _store_prices(self, *values: str):
        for value in values:
            await store_order(value)

    async def test_get_returns_the_record(self):
        # Setup
        entity = await store_order()

        # Test
        found = await orders_reader.get(get_async_session, entity.id)

        # Validation
        assert found is not None and found.id == entity.id

    async def test_get_missing_returns_none(self):
        # Test
        found = await orders_reader.get(get_async_session, uuid4())

        # Validation
        assert found is None

    async def test_get_by_missing_returns_none(self):
        # Setup
        await store_order()

        # Test
        found = await orders_reader.get_by(
            get_async_session, OrderFilterParams(price=Decimal("999"))
        )

        # Validation
        assert found is None

    async def test_get_by_rejects_more_than_one_filter(self):
        # Test / Validation
        with pytest.raises(CoreException):
            await orders_reader.get_by(
                get_async_session,
                OrderFilterParams(price=Decimal("100"), contract_id="UK-BL-MAR-25"),
            )

    @pytest.mark.parametrize(
        "sort_order, expected",
        [("asc", ["90", "100", "110"]), ("desc", ["110", "100", "90"])],
    )
    async def test_get_many_sorts(self, sort_order: str, expected: list[str]):
        # Setup
        await self._store_prices("100", "110", "90")

        # Test
        found = await orders_reader.get_many(
            get_async_session,
            sort=SortParams(sort_by="price", sort_order=sort_order),  # type: ignore[arg-type]
        )

        # Validation
        assert prices(found) == [Decimal(p) for p in expected]

    async def test_get_many_paginates(self):
        # Setup
        await self._store_prices("100", "101", "102", "103", "104")
        sort = SortParams(sort_by="price", sort_order="asc")

        # Test
        page_1 = await orders_reader.get_many(
            get_async_session, sort=sort, limit=2, page=1
        )
        page_2 = await orders_reader.get_many(
            get_async_session, sort=sort, limit=2, page=2
        )
        page_3 = await orders_reader.get_many(
            get_async_session, sort=sort, limit=2, page=3
        )

        # Validation
        assert prices(page_1) == [Decimal("100"), Decimal("101")]
        assert prices(page_2) == [Decimal("102"), Decimal("103")]
        assert prices(page_3) == [Decimal("104")]

    async def test_get_many_treats_page_below_one_as_first_page(self):
        # Setup
        await self._store_prices("100", "101", "102")
        sort = SortParams(sort_by="price", sort_order="asc")

        # Test
        found = await orders_reader.get_many(
            get_async_session, sort=sort, limit=2, page=0
        )

        # Validation
        assert prices(found) == [Decimal("100"), Decimal("101")]

    async def test_get_many_applies_filter(self):
        # Setup
        match = await store_order("100")
        await store_order("101")

        # Test
        found = await orders_reader.get_many(
            get_async_session, filter=OrderFilterParams(price=Decimal("100"))
        )

        # Validation
        assert [o.id for o in found] == [match.id]
