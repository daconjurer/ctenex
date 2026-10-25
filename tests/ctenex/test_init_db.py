from decimal import Decimal

from sqlalchemy import func, select

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import Contract, Country
from ctenex.init_db import init_db
from tests.fixtures.db import (
    async_session,  # noqa: F401
    engine,  # noqa: F401
    setup_and_teardown_db,  # noqa: F401
)


async def count(entity) -> int:
    async with get_async_session() as session:
        return await session.scalar(select(func.count()).select_from(entity)) or 0


class TestInitDb:
    async def test_seeds_reference_data(self):
        # test
        await init_db()

        # validation
        assert await count(Country) == 1
        assert await count(Contract) == 1

    async def test_second_run_adds_no_duplicates(self):
        # setup
        await init_db()

        # test
        await init_db()

        # validation
        assert await count(Country) == 1
        assert await count(Contract) == 1

    async def test_second_run_keeps_existing_data(self):
        # setup
        await init_db()
        async with get_async_session() as session:
            session.add(Country(country_id="DE", name="Germany"))
            contract = await session.scalar(
                select(Contract).where(
                    Contract.contract_id == ContractCode.UK_BL_MAR_25
                )
            )
            assert contract is not None
            contract.tick_size = Decimal("0.05")
            await session.commit()

        # test
        await init_db()

        # validation
        assert await count(Country) == 2
        async with get_async_session() as session:
            tick_size = await session.scalar(select(Contract.tick_size))
        assert tick_size == Decimal("0.05")

    async def test_reset_wipes_and_reseeds(self):
        # setup
        await init_db()
        async with get_async_session() as session:
            session.add(Country(country_id="DE", name="Germany"))
            await session.commit()

        # test
        await init_db(reset=True)

        # validation
        assert await count(Country) == 1
        assert await count(Contract) == 1
