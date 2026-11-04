"""Postgres failures reproduced against the running app.

Each test states the behaviour the app should have; the xfail ones fail today.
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
from ctenex.domain.persistence.ownership import (
    APPLICATION_NAME,
    ContractAlreadyOwnedError,
    ContractOwnership,
)
from ctenex.seed import DE_BL_MAR_25, UK_BL_MAR_25
from ctenex.settings.application import get_app_settings

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db", "supported_contracts")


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


def _count(query: str, **params) -> int:
    async def run():
        engine = create_custom_engine(str(get_app_settings().db.uri))
        async with engine.connect() as conn:
            count = await conn.scalar(text(query), params)
        await engine.dispose()
        return count

    return asyncio.run(run())


class TestOwnershipConnectionDies:
    def test_the_app_stops_writing_the_contract_it_no_longer_owns(self):
        with TestClient(create_app(routers=[router], lifespan=lifespan)) as client:
            # test: the database drops the session holding the contract's advisory
            # lock (a bigint key's low 32 bits)
            _run(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' "
                "AND objid = (hashtext(:key)::bigint & 4294967295)::oid",
                key=f"ctenex:contract:{UK_BL_MAR_25}",
            )
            time.sleep(0.1)
            lost = client.post("/v1/orders", json=_order("buy"))
            kept = client.post(
                "/v1/orders",
                json={**_order("buy"), "contract_id": DE_BL_MAR_25},
            )

        # validation: another process may own the contract now, so writing would make
        # two writers; the other contracts are still owned
        assert lost.status_code == 503
        assert kept.status_code == 200


class TestOwnershipLostMidCycle:
    def test_a_write_under_way_does_not_land_once_another_owner_has_the_contract(
        self,
    ):
        locked, taken = threading.Event(), threading.Event()
        trader_id = str(uuid4())

        async def take_the_contract_mid_cycle():
            # Hold the orders table so the app's journal write waits on it, end the
            # session holding the ownership locks, and let a second owner take the
            # contract before the write may go on
            engine = create_custom_engine(str(get_app_settings().db.uri))
            second_engine = create_custom_engine(str(get_app_settings().db.uri))
            second = ContractOwnership(second_engine)
            async with engine.connect() as conn:
                transaction = await conn.begin()
                await conn.execute(
                    text("LOCK TABLE book.orders IN ACCESS EXCLUSIVE MODE"),
                )
                locked.set()
                waiting = text(
                    "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'",
                )
                while not await conn.scalar(waiting):
                    await asyncio.sleep(0.05)
                await conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE application_name = :name",
                    ),
                    {"name": APPLICATION_NAME},
                )
                for _ in range(50):
                    try:
                        await second.acquire([UK_BL_MAR_25])
                        taken.set()
                        break
                    except ContractAlreadyOwnedError:
                        await asyncio.sleep(0.1)
                await transaction.commit()
            # The second owner keeps the contract until the write has had its chance
            await asyncio.sleep(0.5)
            await second.release()
            await engine.dispose()
            await second_engine.dispose()

        coordinator = threading.Thread(
            target=asyncio.run,
            args=(take_the_contract_mid_cycle(),),
        )
        with TestClient(
            create_app(routers=[router], lifespan=lifespan),
            raise_server_exceptions=False,
        ) as client:
            coordinator.start()
            locked.wait(timeout=5)
            client.post("/v1/orders", json={**_order("buy"), "trader_id": trader_id})
            coordinator.join()

        # validation: the order was matched by an owner that had lost the contract, so
        # it must not be in the journal the second owner rebuilds from
        query = "SELECT count(*) FROM book.orders WHERE trader_id = :id"
        assert taken.is_set()
        assert _count(query, id=trader_id) == 0


class TestWriteConnectionDiesMidCycle:
    @pytest.mark.xfail(
        strict=True,
        reason="a halted contract only comes back after a restart",
    )
    def test_the_contract_serves_again_once_postgres_answers(self):
        locked = threading.Event()

        async def kill_the_blocked_write():
            # Hold the orders table so the app's journal write waits on it, then end the
            # waiting session: the write's connection dies mid-cycle
            engine = create_custom_engine(str(get_app_settings().db.uri))
            async with engine.begin() as conn:
                await conn.execute(
                    text("LOCK TABLE book.orders IN ACCESS EXCLUSIVE MODE"),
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
