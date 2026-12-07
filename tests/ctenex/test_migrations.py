import asyncio
from itertools import count
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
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

INSERT_ANY_ORDER = (
    "INSERT INTO book.orders (id, contract_id, trader_id, side, type, price, quantity, "
    "remaining_quantity, status, cancel_reason, is_deleted, is_active) "
    "VALUES (:id, 'C', gen_random_uuid(), 'buy', :type, :price, :quantity, "
    ":remaining, :status, :reason, false, true)"
)
# The place command an order is stored with; its fields are not checked against the
# order's, only that it exists
INSERT_COMMAND = (
    "INSERT INTO book.commands (contract_id, sequence, at, engine_version, kind, "
    "trader_id, side, type, price, quantity) "
    "VALUES (:contract, :id, now(), 1, 'place', gen_random_uuid(), 'buy', 'limit', "
    "100, 1)"
)
INSERT_ANY_COMMAND = (
    "INSERT INTO book.commands (contract_id, sequence, at, engine_version, kind, "
    "trader_id, side, type, price, quantity, order_id) "
    "VALUES ('C', :sequence, now(), 1, :kind, :trader_id, :side, :type, :price, "
    ":quantity, :order_id)"
)
# A limit place command, which every rule accepts; each test breaks one thing
VALID_PLACE = {
    "sequence": 1,
    "kind": "place",
    "trader_id": uuid4(),
    "side": "buy",
    "type": "limit",
    "price": 100,
    "quantity": 10,
    "order_id": None,
}
CANCEL = {
    **VALID_PLACE,
    "kind": "cancel",
    "trader_id": None,
    "side": None,
    "type": None,
    "price": None,
    "quantity": None,
    "order_id": 1,
}


async def journal(conn: AsyncConnection, contract: str, order_id: int) -> None:
    """Journal a place command for the order `(contract, order_id)` to be stored."""
    await conn.execute(text(INSERT_COMMAND), {"contract": contract, "id": order_id})


# An open limit order, which every rule accepts; each test breaks one thing
VALID_ORDER = {
    "id": None,
    "type": "limit",
    "price": 100,
    "quantity": 10,
    "remaining": 10,
    "status": "open",
    "reason": None,
}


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
        await run(command.upgrade, "0005")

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
                    {"id": 1, "status": "cancelled"},
                )

    async def test_market_orders_lose_the_price_they_needed_before_0002(
        self,
        engine: AsyncEngine,
    ):
        # setup: a filled market order with a price, as the fourth revision allows
        await run(command.upgrade, "0004")
        async with engine.begin() as conn:
            await conn.execute(
                text(INSERT_ANY_ORDER),
                {
                    **VALID_ORDER,
                    "id": uuid4(),
                    "type": "market",
                    "remaining": 0,
                    "status": "filled",
                },
            )

        # test
        await run(command.upgrade, "0005")

        # validation
        async with engine.connect() as conn:
            price = await conn.scalar(text("SELECT price FROM book.orders"))
        assert price is None

    async def test_the_migrated_schema_accepts_an_order_that_keeps_the_rules(
        self,
        engine: AsyncEngine,
    ):
        # setup
        await run(command.upgrade, "head")

        # test
        ids = count(1)
        async with engine.begin() as conn:
            for order in (
                VALID_ORDER,
                {**VALID_ORDER, "price": -50},  # no rule on the price's sign
                {**VALID_ORDER, "remaining": 4, "status": "partially_filled"},
                {
                    **VALID_ORDER,
                    "remaining": 4,
                    "status": "cancelled",
                    "reason": "user",
                },
                {
                    **VALID_ORDER,
                    "type": "market",
                    "price": None,
                    "remaining": 0,
                    "status": "filled",
                },
            ):
                order_id = next(ids)
                await journal(conn, "C", order_id)
                await conn.execute(text(INSERT_ANY_ORDER), {**order, "id": order_id})

        # validation
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM book.orders")) == 5

    @pytest.mark.parametrize(
        "broken, constraint",
        [
            ({"quantity": 0, "remaining": 0, "status": "filled"}, "quantity_positive"),
            ({"price": None}, "price_iff_limit"),
            (
                {"type": "market", "remaining": 0, "status": "filled"},
                "price_iff_limit",
            ),
            ({"remaining": 11}, "remaining_within_quantity"),
            ({"remaining": 4}, "status_agrees_with_remaining"),
            ({"status": "partially_filled"}, "status_agrees_with_remaining"),
            ({"remaining": 4, "status": "filled"}, "status_agrees_with_remaining"),
            (
                {"remaining": 0, "status": "cancelled", "reason": "user"},
                "status_agrees_with_remaining",
            ),
            ({"status": "pending"}, "status_agrees_with_remaining"),
            ({"type": "market", "price": None}, "market_never_rests"),
        ],
    )
    async def test_the_migrated_schema_rejects_an_order_that_breaks_a_rule(
        self,
        engine: AsyncEngine,
        broken: dict,
        constraint: str,
    ):
        # setup
        await run(command.upgrade, "head")

        # test and validation
        with pytest.raises(IntegrityError, match=f"ck_orders_{constraint}"):
            async with engine.begin() as conn:
                await conn.execute(
                    text(INSERT_ANY_ORDER),
                    {**VALID_ORDER, **broken, "id": 1},
                )

    async def test_sequence_ids_empty_the_book_and_drop_the_history_tables(
        self,
        engine: AsyncEngine,
    ):
        # setup: an order as 0005 left them, under a UUID
        await run(command.upgrade, "0005")
        async with engine.begin() as conn:
            await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": uuid4()})

        # test
        await run(command.upgrade, "0006")

        # validation
        async with engine.connect() as conn:
            orders = await conn.scalar(text("SELECT count(*) FROM book.orders"))
            history = await conn.scalar(
                text("SELECT count(*) FROM pg_namespace WHERE nspname = 'history'"),
            )
        assert (orders, history) == (0, 0)

    async def test_an_order_id_is_unique_only_within_its_contract(
        self,
        engine: AsyncEngine,
    ):
        # setup
        await run(command.upgrade, "head")
        async with engine.begin() as conn:
            for contract in ("C", "D"):
                await journal(conn, contract, 1)
            await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": 1})
            await conn.execute(
                text(INSERT_ANY_ORDER.replace("'C'", "'D'")),
                {**VALID_ORDER, "id": 1},
            )

        # test and validation: the key is checked before the command is looked for
        with pytest.raises(IntegrityError, match="orders_pkey"):
            async with engine.begin() as conn:
                await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": 1})

    async def test_a_trade_names_orders_of_its_own_contract(
        self,
        engine: AsyncEngine,
    ):
        # setup: order 1 in C and order 2 in D
        await run(command.upgrade, "head")
        async with engine.begin() as conn:
            await journal(conn, "C", 1)
            await journal(conn, "D", 2)
            await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": 1})
            await conn.execute(
                text(INSERT_ANY_ORDER.replace("'C'", "'D'")),
                {**VALID_ORDER, "id": 2},
            )

        # test and validation: a trade in C cannot name D's order
        with pytest.raises(IntegrityError, match="sell_order_id_fkey"):
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO book.trades (contract_id, sequence, fill, "
                        "buy_order_id, sell_order_id, price, quantity, generated_at, "
                        "is_deleted, is_active) "
                        "VALUES ('C', 2, 1, 1, 2, 100, 1, now(), false, true)",
                    ),
                )

    async def test_the_command_journal_empties_the_book(self, engine: AsyncEngine):
        # setup: an order as 0006 left them, with no command to journal it under
        await run(command.upgrade, "0006")
        async with engine.begin() as conn:
            await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": 1})

        # test
        await run(command.upgrade, "0007")

        # validation
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM book.orders")) == 0

    async def test_an_order_is_stored_only_with_its_command(self, engine: AsyncEngine):
        # setup
        await run(command.upgrade, "head")

        # test and validation
        with pytest.raises(IntegrityError, match="orders_contract_id_id_fkey"):
            async with engine.begin() as conn:
                await conn.execute(text(INSERT_ANY_ORDER), {**VALID_ORDER, "id": 1})

    async def test_the_journal_accepts_a_command_of_each_kind(
        self,
        engine: AsyncEngine,
    ):
        # setup
        await run(command.upgrade, "head")

        # test
        async with engine.begin() as conn:
            for row in (
                VALID_PLACE,
                {**VALID_PLACE, "sequence": 2, "type": "market", "price": None},
                {**CANCEL, "sequence": 3},
            ):
                await conn.execute(text(INSERT_ANY_COMMAND), row)

        # validation
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM book.commands")) == 3

    @pytest.mark.parametrize(
        "broken, constraint",
        [
            ({**VALID_PLACE, "sequence": 0}, "sequence_positive"),
            ({**VALID_PLACE, "kind": "amend"}, "fields_agree_with_kind"),
            ({**VALID_PLACE, "trader_id": None}, "fields_agree_with_kind"),
            ({**VALID_PLACE, "order_id": 1}, "fields_agree_with_kind"),
            ({**CANCEL, "order_id": None}, "fields_agree_with_kind"),
            ({**CANCEL, "quantity": 10}, "fields_agree_with_kind"),
            ({**VALID_PLACE, "quantity": 0}, "quantity_positive"),
            ({**VALID_PLACE, "price": None}, "price_iff_limit"),
            ({**VALID_PLACE, "type": "market"}, "price_iff_limit"),
        ],
    )
    async def test_the_journal_refuses_a_command_that_breaks_its_kind(
        self,
        engine: AsyncEngine,
        broken: dict[str, object],
        constraint: str,
    ):
        # setup
        await run(command.upgrade, "head")

        # test and validation
        with pytest.raises(IntegrityError, match=f"ck_commands_{constraint}"):
            async with engine.begin() as conn:
                await conn.execute(text(INSERT_ANY_COMMAND), broken)
