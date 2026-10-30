from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI

from ctenex.api.v1.lifespan import refresh_contracts
from ctenex.core.db.async_session import (
    create_custom_engine,
    db_connection,
    get_async_session,
)
from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import Commodity, DeliveryPeriod
from ctenex.domain.persistence.reader import ContractReader
from ctenex.domain.persistence.tables import ContractRow
from ctenex.settings.application import get_app_settings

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
                ),
            )
            await session.commit()

        # test
        await refresh_contracts(app, ContractReader(get_async_session))

        # validation
        assert set(app.state.contracts) == {"UK-BL-MAR-25", "UK-BL-APR-25"}


@pytest.mark.usefixtures("supported_contract_gb")
class TestRestart:
    def test_a_restarted_app_matches_against_the_book_it_had(self):
        # setup
        from uuid import uuid4

        from fastapi.testclient import TestClient

        from ctenex.api.app_factory import create_app
        from ctenex.api.v1.controllers.exchange import router
        from ctenex.api.v1.lifespan import lifespan

        def order(side: str, price: str, quantity: str, trader=None) -> dict:
            return {
                "contract_id": ContractCode.UK_BL_MAR_25.value,
                "trader_id": str(trader or uuid4()),
                "side": side,
                "type": "limit",
                "price": price,
                "quantity": quantity,
            }

        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            first = client.post("/v1/orders", json=order("buy", "100", "10")).json()
            second = client.post("/v1/orders", json=order("buy", "100", "10")).json()
            client.post("/v1/orders", json=order("sell", "100", "4"))  # first: 6 left
            ask = client.post("/v1/orders", json=order("sell", "105", "5")).json()
            cancelled = client.post("/v1/orders", json=order("sell", "101", "5")).json()
            client.delete(f"/v1/orders/{cancelled['id']}")

        # test
        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            probe = client.post("/v1/orders", json=order("sell", "100", "10")).json()
            lifted = client.post("/v1/orders", json=order("buy", "105", "5")).json()
            placed = {
                o["id"]: datetime.fromisoformat(o["placed_at"])
                for o in client.get("/v1/orders").json()
            }

        # validation: time priority and remaining quantities survived the restart,
        # and filled and cancelled orders did not come back
        assert [(t["buy_order_id"], t["quantity"]) for t in probe["trades"]] == [
            (first["id"], "6.00"),
            (second["id"], "4.00"),
        ]
        assert [t["sell_order_id"] for t in lifted["trades"]] == [ask["id"]]
        assert placed[probe["id"]] > placed[second["id"]]


class TestOwnership:
    def test_a_second_app_cannot_serve_the_same_contracts(self):
        # setup
        from fastapi.testclient import TestClient

        from ctenex.api.app_factory import create_app
        from ctenex.api.v1.lifespan import lifespan
        from ctenex.domain.persistence.ownership import ContractAlreadyOwnedError

        with TestClient(create_app(routers=[], lifespan=lifespan)) as client:
            # A second process would not share this pool, and its connections belong
            # to this client's event loop, so the second app must not reuse them
            assert client.portal
            client.portal.call(db_connection.close_engine)

            # test
            with pytest.raises(ContractAlreadyOwnedError):
                with TestClient(create_app(routers=[], lifespan=lifespan)):
                    pass

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_a_failed_startup_releases_the_contracts(self):
        # setup
        import asyncio

        from fastapi.testclient import TestClient
        from sqlalchemy import text

        from ctenex.api.app_factory import create_app
        from ctenex.api.v1.controllers.exchange import router
        from ctenex.api.v1.lifespan import lifespan
        from ctenex.domain.engine.recovery import CrossedBookError

        def order(side: str, price: str) -> dict:
            return {
                "contract_id": ContractCode.UK_BL_MAR_25.value,
                "trader_id": str(uuid4()),
                "side": side,
                "type": "limit",
                "price": price,
                "quantity": "5",
            }

        async def execute(sql: str, **params):
            engine = create_custom_engine(str(get_app_settings().db.uri))
            async with engine.begin() as conn:
                await conn.execute(text(sql), params)
            await engine.dispose()

        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            client.post("/v1/orders", json=order("buy", "100"))
            ask = client.post("/v1/orders", json=order("sell", "105")).json()
        # A book the engine never produces, so the next startup refuses it
        asyncio.run(
            execute("UPDATE book.orders SET price = 99 WHERE id = :id", id=ask["id"]),
        )
        with pytest.raises(CrossedBookError):
            with TestClient(create_app(routers=[router], lifespan=lifespan)):
                pass
        asyncio.run(execute("DELETE FROM book.orders WHERE id = :id", id=ask["id"]))

        # test: the same process starts again once the data is repaired
        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            response = client.post("/v1/orders", json=order("sell", "100"))

        # validation
        assert response.status_code == 200
