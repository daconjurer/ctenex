from datetime import datetime
from decimal import Decimal

from fastapi import FastAPI

from ctenex.api.v1.lifespan import refresh_contracts
from ctenex.core.db.async_session import get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import Commodity, Contract, DeliveryPeriod
from tests.fixtures.db import (
    async_session,  # noqa: F401
    engine,  # noqa: F401
    setup_and_teardown_db,  # noqa: F401
)
from tests.fixtures.domain import supported_contract_gb  # noqa: F401


class TestRefreshContracts:
    async def test_loads_contracts_by_id(
        self,
        supported_contract_gb,  # noqa: F811
    ):
        # setup
        app = FastAPI()

        # test
        await refresh_contracts(app)

        # validation
        assert list(app.state.contracts) == [ContractCode.UK_BL_MAR_25]

    async def test_picks_up_new_contracts(
        self,
        supported_contract_gb,  # noqa: F811
    ):
        # setup
        app = FastAPI()
        await refresh_contracts(app)
        async with get_async_session() as session:
            session.add(
                Contract(
                    contract_id="UK-BL-APR-25",
                    commodity=Commodity.POWER,
                    delivery_period=DeliveryPeriod.MONTHLY,
                    contract_size=Decimal("1"),
                    tick_size=Decimal("0.01"),
                    location="GB",
                    start_date=datetime(2025, 4, 1),
                    end_date=datetime(2025, 4, 30),
                )
            )
            await session.commit()

        # test
        await refresh_contracts(app)

        # validation
        assert set(app.state.contracts) == {"UK-BL-MAR-25", "UK-BL-APR-25"}
