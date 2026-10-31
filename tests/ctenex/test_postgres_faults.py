"""Postgres failures reproduced against the app, as found by the VS-540 drill.

Each test states the behaviour the app should have; the xfail ones fail today and are
fixed by VS-547 and VS-541.
"""

import asyncio
import threading
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ctenex.api.app_factory import create_app
from ctenex.api.v1.controllers.exchange import router
from ctenex.api.v1.lifespan import lifespan
from ctenex.core.db.async_session import create_custom_engine
from ctenex.domain.persistence.ownership import APPLICATION_NAME
from ctenex.seed import UK_BL_MAR_25
from ctenex.settings.application import get_app_settings

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db", "supported_contract_gb")


def _order(side: str) -> dict:
    return {
        "contract_id": UK_BL_MAR_25,
        "trader_id": str(uuid4()),
        "side": side,
        "type": "limit",
        "price": "100",
        "quantity": "5",
    }


def _run(statement: str, **params) -> None:
    """Run one statement on its own engine and event loop, outside the app's pool."""

    async def run():
        engine = create_custom_engine(str(get_app_settings().db.uri))
        async with engine.begin() as conn:
            await conn.execute(text(statement), params)
        await engine.dispose()

    asyncio.run(run())


class TestOwnershipConnectionDies:
    @pytest.mark.xfail(
        strict=True,
        reason="VS-547: ownership is lost silently, so a second app can take the "
        "contracts and both fill the same orders",
    )
    def test_the_app_stops_writing_the_contracts_it_no_longer_owns(self):
        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            # test: the database drops the session holding the advisory locks
            _run(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE application_name = :name",
                name=APPLICATION_NAME,
            )
            response = client.post("/v1/orders", json=_order("buy"))

        # validation: another process may own the contracts now, so writing would make
        # two writers
        assert response.status_code == 503


class TestWriteConnectionDiesMidCycle:
    @pytest.mark.xfail(
        strict=True,
        reason="VS-541: a halted contract only comes back after a restart",
    )
    def test_the_contract_serves_again_once_postgres_answers(self):
        locked = threading.Event()

        async def kill_the_blocked_write():
            # Hold the orders table so the app's journal write waits on it, then end the
            # waiting session: the write's connection dies mid-cycle
            engine = create_custom_engine(str(get_app_settings().db.uri))
            async with engine.begin() as conn:
                await conn.execute(
                    text("LOCK TABLE book.orders IN ACCESS EXCLUSIVE MODE")
                )
                locked.set()
                for _ in range(50):
                    killed = await conn.scalar(
                        text(
                            "SELECT count(pg_terminate_backend(pid)) "
                            "FROM pg_stat_activity WHERE wait_event_type = 'Lock'",
                        ),
                    )
                    if killed:
                        break
                    await asyncio.sleep(0.1)
            await engine.dispose()

        killer = threading.Thread(target=asyncio.run, args=(kill_the_blocked_write(),))
        with TestClient(
            create_app(routers=[router], lifespan=lifespan),
            raise_server_exceptions=False,
        ) as client:
            killer.start()
            locked.wait(timeout=5)
            failed = client.post("/v1/orders", json=_order("buy"))
            killer.join()

            # test: Postgres answers again, so the contract should come back on its own
            deadline = time.monotonic() + 3
            while (
                response := client.post("/v1/orders", json=_order("buy"))
            ).status_code != 200:
                if time.monotonic() > deadline:
                    break
                time.sleep(0.1)

        # validation
        assert failed.status_code == 500
        assert response.status_code == 200
