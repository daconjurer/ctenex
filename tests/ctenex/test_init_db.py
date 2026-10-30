from decimal import Decimal

import pytest
from sqlalchemy import func, select

from ctenex.core.db.async_session import get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.persistence.seed import (
    build_contracts,
    build_countries,
    build_currencies,
    build_units,
)
from ctenex.domain.persistence.tables import ContractRow, Country, Currency, Unit
from ctenex.init_db import init_db

COUNTRIES, CONTRACTS = len(build_countries()), len(build_contracts())
UNITS, CURRENCIES = len(build_units()), len(build_currencies())

pytestmark = pytest.mark.usefixtures("empty_db")


async def count(entity) -> int:
    async with get_async_session() as session:
        return await session.scalar(select(func.count()).select_from(entity)) or 0


class TestInitDb:
    async def test_seeds_reference_data(self):
        # test
        await init_db()

        # validation
        assert await count(Country) == COUNTRIES
        assert await count(ContractRow) == CONTRACTS
        assert await count(Unit) == UNITS
        assert await count(Currency) == CURRENCIES

    async def test_second_run_adds_no_duplicates(self):
        # setup
        await init_db()

        # test
        await init_db()

        # validation
        assert await count(Country) == COUNTRIES
        assert await count(ContractRow) == CONTRACTS

    async def test_second_run_keeps_existing_data(self):
        # setup
        await init_db()
        async with get_async_session() as session:
            session.add(Country(country_id="FR", name="France"))
            contract = await session.scalar(
                select(ContractRow).where(
                    ContractRow.contract_id == ContractCode.UK_BL_MAR_25,
                ),
            )
            assert contract is not None
            contract.tick_size = Decimal("0.05")
            await session.commit()

        # test
        await init_db()

        # validation
        assert await count(Country) == COUNTRIES + 1
        async with get_async_session() as session:
            tick_size = await session.scalar(
                select(ContractRow.tick_size).where(
                    ContractRow.contract_id == ContractCode.UK_BL_MAR_25,
                ),
            )
        assert tick_size == Decimal("0.05")

    async def test_reset_wipes_and_reseeds(self):
        # setup
        await init_db()
        async with get_async_session() as session:
            session.add(Country(country_id="FR", name="France"))
            await session.commit()

        # test
        await init_db(reset=True)

        # validation
        assert await count(Country) == COUNTRIES
        assert await count(ContractRow) == CONTRACTS
