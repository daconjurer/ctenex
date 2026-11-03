import asyncio

import pytest
import pytest_asyncio
from sqlalchemy import make_url, text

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


async def _terminate_the_owner(other_pg) -> None:
    async with other_pg.connect() as conn:
        await conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND pid <> pg_backend_pid()",
            ),
        )


class TestOwnershipLoss:
    async def test_held_while_owning_and_not_after_release(self, pg):
        # Setup
        ownership = ContractOwnership(pg)

        # Test
        async with ownership.owning(CONTRACTS):
            held = ownership.held()

        # Validation
        assert held
        assert not ownership.held()

    async def test_a_session_that_ends_is_noticed_at_once(self, pg, other_pg):
        # Setup: no pings, so only the end of the session can tell
        ownership = ContractOwnership(pg, ping_interval=3600)

        async with ownership.owning(CONTRACTS):
            # Test
            await _terminate_the_owner(other_pg)
            await asyncio.sleep(0.1)

            # Validation
            assert not ownership.held()

    async def test_a_silent_connection_is_noticed_by_the_ping(self, pg, other_pg):
        # Setup: stop listening for the session's end, as when a network cut leaves
        # the connection open on this side, so only the ping can tell
        ownership = ContractOwnership(pg, ping_interval=0.05)

        async with ownership.owning(CONTRACTS):
            assert ownership._driver_conn
            ownership._driver_conn.remove_termination_listener(ownership._on_terminated)

            # Test
            await _terminate_the_owner(other_pg)
            await asyncio.sleep(0.3)

            # Validation
            assert not ownership.held()

    @pytest.mark.xfail(
        strict=True,
        reason="a ping that times out is cancelled, and the cancelled query discards "
        "the connection once traffic resumes: the session ends and the locks with it",
    )
    async def test_a_stall_longer_than_the_ping_keeps_ownership(self, stalling_pg):
        # Setup
        engine, proxy = stalling_pg
        ownership = ContractOwnership(engine, ping_interval=0.05)

        async with ownership.owning(CONTRACTS):
            # Test: the network stalls for several pings, then recovers; Postgres
            # kept the session, and the locks on it, the whole time
            proxy.stall()
            await asyncio.sleep(0.3)
            proxy.resume()
            await asyncio.sleep(0.3)

            # Validation
            assert ownership.held()
