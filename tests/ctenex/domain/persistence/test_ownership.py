import pytest
import pytest_asyncio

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
