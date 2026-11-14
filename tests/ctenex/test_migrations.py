import asyncio
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from alembic import command
from ctenex.core.db.base import Base
from ctenex.init_db import alembic_config
from ctenex.settings.application import get_app_settings

pytestmark = pytest.mark.usefixtures("empty_db")


@pytest_asyncio.fixture
async def engine():
    # Per test, so its connections belong to the test's own event loop
    engine = create_async_engine(str(get_app_settings().db.uri), poolclass=NullPool)
    yield engine
    await engine.dispose()


async def run(action, revision: str) -> None:
    await asyncio.to_thread(action, alembic_config(), revision)


async def is_nullable(engine: AsyncEngine, schema: str, table: str) -> bool:
    async with engine.connect() as conn:
        value = await conn.scalar(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t AND column_name = 'price'",
            ),
            {"s": schema, "t": table},
        )
    return value == "YES"


INSERT_COUNTRY = (
    "INSERT INTO metadata.countries (id, country_id, name, is_deleted, is_active) "
    "VALUES (gen_random_uuid(), :id, :id, false, true)"
)
INSERT_CONTRACT = (
    "INSERT INTO metadata.contracts (id, contract_id, commodity, delivery_period, "
    "start_date, end_date, tick_size, contract_size, location, is_deleted, is_active) "
    "VALUES (gen_random_uuid(), :id, 'power', 'monthly', now(), now(), 0.01, 1, "
    ":country, false, true)"
)


INSERT_ORDER = (
    "INSERT INTO book.orders (id, contract_id, trader_id, side, type, price, quantity, "
    "remaining_quantity, status, is_deleted, is_active) "
    "VALUES (:id, 'C', gen_random_uuid(), 'buy', 'limit', 100, 1, 1, :status, false, true)"
)


class TestMigrations:
    async def test_head_matches_the_models(self, engine: AsyncEngine):
        # setup
        await run(command.upgrade, "head")

        # test
        async with engine.connect() as conn:
            diff = await conn.run_sync(
                lambda c: compare_metadata(
                    MigrationContext.configure(c, opts={"include_schemas": True}),
                    Base.metadata,
                ),
            )

        # validation
        assert diff == []

    async def test_order_price_is_nullable_only_after_the_second_revision(
        self,
        engine: AsyncEngine,
    ):
        # test
        await run(command.upgrade, "0001")
        before = await is_nullable(engine, "book", "orders")
        await run(command.upgrade, "head")
        after = await is_nullable(engine, "book", "orders")

        # validation
        assert (before, after) == (False, True)

    async def test_downgrade_to_empty_and_back(self, engine: AsyncEngine):
        # setup
        await run(command.upgrade, "head")

        # test
        await run(command.downgrade, "base")
        await run(command.upgrade, "head")

        # validation
        assert await is_nullable(engine, "book", "orders")

    async def test_contracts_are_backfilled_with_a_unit_and_a_currency(
        self,
        engine: AsyncEngine,
    ):
        # setup: contracts as the second revision left them
        await run(command.upgrade, "0002")
        async with engine.begin() as conn:
            for country in ("GB", "DE"):
                await conn.execute(text(INSERT_COUNTRY), {"id": country})
                await conn.execute(
                    text(INSERT_CONTRACT),
                    {"id": f"C-{country}", "country": country},
                )

        # test
        await run(command.upgrade, "head")

        # validation
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT location, quantity_unit, currency "
                        "FROM metadata.contracts ORDER BY location",
                    ),
                )
            ).all()
        assert [tuple(r) for r in rows] == [("DE", "MW", "EUR"), ("GB", "MW", "GBP")]

    async def test_a_contract_in_an_unknown_location_stops_the_migration(
        self,
        engine: AsyncEngine,
    ):
        # setup
        await run(command.upgrade, "0002")
        async with engine.begin() as conn:
            await conn.execute(text(INSERT_COUNTRY), {"id": "FR"})
            await conn.execute(text(INSERT_CONTRACT), {"id": "C-FR", "country": "FR"})

        # test and validation: no currency is guessed, so the NOT NULL step fails
        with pytest.raises(IntegrityError):
            await run(command.upgrade, "head")

    async def test_cancelled_orders_are_backfilled_with_the_user_reason(
        self,
        engine: AsyncEngine,
    ):
        # setup: a cancelled and an open order as the third revision left them
        await run(command.upgrade, "0003")
        async with engine.begin() as conn:
            for status in ("cancelled", "open"):
                await conn.execute(
                    text(INSERT_ORDER),
                    {"id": uuid4(), "status": status},
                )

        # test
        await run(command.upgrade, "head")

        # validation
        async with engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT status, cancel_reason FROM book.orders ORDER BY status",
                    ),
                )
            ).all()
        assert [tuple(r) for r in rows] == [("cancelled", "user"), ("open", None)]

    async def test_the_migrated_schema_rejects_a_cancelled_order_without_a_reason(
        self,
        engine: AsyncEngine,
    ):
        # setup
        await run(command.upgrade, "head")

        # test and validation
        with pytest.raises(IntegrityError, match="ck_orders_cancel_reason"):
            async with engine.begin() as conn:
                await conn.execute(
                    text(INSERT_ORDER),
                    {"id": uuid4(), "status": "cancelled"},
                )
