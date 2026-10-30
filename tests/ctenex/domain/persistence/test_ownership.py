import pytest
import pytest_asyncio
from sqlalchemy import text

from ctenex.core.db.async_session import create_custom_engine
from ctenex.domain.contracts import ContractCode
from ctenex.domain.persistence.ownership import (
    ContractAlreadyOwnedError,
    ContractOwnership,
)
from ctenex.settings.application import get_app_settings

CONTRACTS = list(ContractCode)


@pytest_asyncio.fixture
async def pg():
    # Its own engine: pooled connections belong to the event loop of the test that opened them
    engine = create_custom_engine(str(get_app_settings().db.uri))
    yield engine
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
