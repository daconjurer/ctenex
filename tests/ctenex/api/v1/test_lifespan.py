from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI

from ctenex.api.v1.lifespan import refresh_contracts
from ctenex.core.db.async_session import get_async_session
from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import Commodity, DeliveryPeriod
from ctenex.domain.persistence.reader import ContractReader
from ctenex.domain.persistence.tables import ContractRow

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db")


class TestRefreshContracts:
    async def test_loads_contracts_by_id(
        self,
        supported_contract_gb,
    ):
        # setup
        app = FastAPI()

        # test
        await refresh_contracts(app, ContractReader(get_async_session))

        # validation
        assert list(app.state.contracts) == [ContractCode.UK_BL_MAR_25]

    async def test_picks_up_new_contracts(
        self,
        supported_contract_gb,
    ):
        # setup
        app = FastAPI()
        await refresh_contracts(app, ContractReader(get_async_session))
        async with get_async_session() as session:
            session.add(
                ContractRow(
                    contract_id="UK-BL-APR-25",
                    commodity=Commodity.POWER,
                    delivery_period=DeliveryPeriod.MONTHLY,
                    contract_size=Decimal("1"),
                    tick_size=Decimal("0.01"),
                    location="GB",
                    quantity_unit="MW",
                    currency="GBP",
                    start_date=datetime(2025, 4, 1),
                    end_date=datetime(2025, 4, 30),
                )
            )
            await session.commit()

        # test
        await refresh_contracts(app, ContractReader(get_async_session))

        # validation
        assert set(app.state.contracts) == {"UK-BL-MAR-25", "UK-BL-APR-25"}


class TestOwnership:
    def test_a_second_stateless_app_cannot_serve_the_same_contracts(self):
        # setup
        from fastapi.testclient import TestClient

        from ctenex.api.app_factory import create_app
        from ctenex.api.v1.lifespan import lifespan
        from ctenex.domain.persistence.ownership import ContractAlreadyOwnedError

        with TestClient(create_app(routers=[], lifespan=lifespan)):
            # test
            with pytest.raises(ContractAlreadyOwnedError):
                with TestClient(create_app(routers=[], lifespan=lifespan)):
                    pass
