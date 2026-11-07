import asyncio

import pytest
import pytest_asyncio
from loguru import logger
from sqlalchemy import make_url, text
from sqlalchemy.exc import DBAPIError

from ctenex.core.db.async_session import create_custom_engine
from ctenex.domain.persistence.ownership import (
    ContractAlreadyOwnedError,
    ContractOwnership,
)
from ctenex.seed import SEEDED_CONTRACTS
from ctenex.settings.application import get_app_settings
from tests.fixtures.stalling_proxy import StallingProxy

CONTRACTS = list(SEEDED_CONTRACTS)


@pytest_asyncio.fixture
async def pg():
    # Its own engine, opened and disposed in the test's event loop
    engine = create_custom_engine(str(get_app_settings().db.uri))
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def stalling_pg():
    # An engine that reaches Postgres through a proxy the test can stall
    url = make_url(str(get_app_settings().db.uri))
    async with StallingProxy(
        url.host or "localhost",
        url.port or 5432,
    ).running() as proxy:
        engine = create_custom_engine(
            url.set(host="127.0.0.1", port=proxy.port).render_as_string(
                hide_password=False,
            ),
        )
        yield engine, proxy
        await engine.dispose()


@pytest_asyncio.fixture
async def other_pg():
    # A second engine, so a lock leaked on a pooled connection of the first is held by
    # another database session: the same session would be granted its own lock again
    engine = create_custom_engine(str(get_app_settings().db.uri))
    yield engine
    await engine.dispose()


class TestContractOwnership:
    async def test_a_second_owner_is_refused_until_the_first_releases(self, pg):
        # Setup
        first, second = ContractOwnership(pg), ContractOwnership(pg)
        await first.acquire(CONTRACTS)

        # Test
        with pytest.raises(ContractAlreadyOwnedError) as refused:
            await second.acquire(CONTRACTS)
        await first.release()
        await second.acquire(CONTRACTS)

        # Validation
        assert refused.value.contract == CONTRACTS[0]
        assert str(CONTRACTS[0]) in str(refused.value)
        await second.release()

    async def test_a_refused_acquire_releases_the_locks_it_already_took(
        self,
        pg,
        other_pg,
    ):
        # Setup: someone else owns the last contract, so a full acquire fails after
        # it has already taken the others
        last = CONTRACTS[-1]
        holder, refused = ContractOwnership(pg), ContractOwnership(pg)
        other = ContractOwnership(other_pg)
        await holder.acquire([last])
        with pytest.raises(ContractAlreadyOwnedError):
            await refused.acquire(CONTRACTS)

        # Test
        await other.acquire(CONTRACTS[:-1])

        # Validation: the earlier contracts were free again, no release was needed
        await other.release()
        await holder.release()

    async def test_owning_releases_when_its_body_raises(self, pg, other_pg):
        # Setup
        other = ContractOwnership(other_pg)

        # Test
        with pytest.raises(RuntimeError):
            async with ContractOwnership(pg).owning(CONTRACTS):
                raise RuntimeError("startup failed")

        # Validation
        await other.acquire(CONTRACTS)
        await other.release()

    async def test_owning_exits_cleanly_when_its_connection_was_killed(
        self,
        pg,
        other_pg,
    ):
        # Setup
        other = ContractOwnership(other_pg)

        # Test: the database drops the owner's session, as a restart or failover would
        async with ContractOwnership(pg).owning(CONTRACTS):
            async with other_pg.connect() as conn:
                await conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_locks "
                        "WHERE locktype = 'advisory' AND pid <> pg_backend_pid()",
                    ),
                )

        # Validation: the locks went with the session, and the exit did not raise
        await other.acquire(CONTRACTS)
        await other.release()


async def _terminate_the_owner(other_pg, contract) -> None:
    # The backend holding the contract's advisory lock: a bigint key's low 32 bits
    async with other_pg.connect() as conn:
        await conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' "
                "AND objid = (hashtext(:key)::bigint & 4294967295)::oid",
            ),
            {"key": f"ctenex:contract:{contract}"},
        )


async def _write(ownership, contract) -> None:
    async with ownership.sessions(contract).begin() as session:
        await session.execute(text("SELECT 1"))


class TestOwnershipLoss:
    async def test_held_while_owning_and_not_after_release(self, pg):
        # Setup
        ownership = ContractOwnership(pg)

        # Test
        async with ownership.owning(CONTRACTS):
            held = [ownership.held(c) for c in CONTRACTS]

        # Validation
        assert all(held)
        assert not any(ownership.held(c) for c in CONTRACTS)

    async def test_a_session_that_ends_loses_only_its_contract(self, pg, other_pg):
        # Setup
        lost, kept = CONTRACTS[0], CONTRACTS[1:]
        ownership = ContractOwnership(pg)
        reported = []
        sink = logger.add(reported.append, level="CRITICAL")

        try:
            async with ownership.owning(CONTRACTS):
                # Test
                await _terminate_the_owner(other_pg, lost)
                await asyncio.sleep(0.1)

                # Validation
                assert not ownership.held(lost)
                assert all(ownership.held(c) for c in kept)
        finally:
            logger.remove(sink)

        # The release ends every session too, but only the real loss is reported
        assert len(reported) == 1
        assert f"Ownership of {lost} lost" in reported[0]

    async def test_a_write_fails_once_its_session_has_ended(self, pg, other_pg):
        # Setup: the loss has not been noticed yet, as when the session ends while a
        # cycle is under way
        contract = CONTRACTS[0]
        ownership = ContractOwnership(pg)

        async with ownership.owning(CONTRACTS):
            await _terminate_the_owner(other_pg, contract)

            # Test / Validation: another process may own the contract now
            with pytest.raises(DBAPIError):
                await _write(ownership, contract)

    async def test_a_stall_keeps_ownership_and_the_writes_go_on(self, stalling_pg):
        # Setup
        engine, proxy = stalling_pg
        ownership = ContractOwnership(engine)

        async with ownership.owning(CONTRACTS):
            # Test: the network stalls, then recovers; Postgres kept the sessions, and
            # the locks on them, the whole time
            proxy.stall()
            await asyncio.sleep(0.3)
            proxy.resume()
            await _write(ownership, CONTRACTS[0])

            # Validation
            assert all(ownership.held(c) for c in CONTRACTS)
