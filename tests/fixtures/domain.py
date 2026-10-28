from datetime import UTC, datetime
from decimal import Decimal
from typing import Iterator
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ctenex.api.app_factory import create_app
from ctenex.api.controllers.status import router as status_router
from ctenex.api.v1.controllers.exchange import router as stateless_exchange_router
from ctenex.api.v1.in_memory.controllers.exchange import (
    router as stateful_exchange_router,
)
from ctenex.api.v1.in_memory.lifespan import lifespan
from ctenex.api.v1.lifespan import lifespan as stateless_lifespan
from ctenex.core.db.async_session import create_custom_engine
from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.models import Order
from ctenex.domain.enums import Commodity, DeliveryPeriod, OrderSide, OrderType
from ctenex.domain.persistence.seed import (
    build_contracts,
    build_countries,
    build_currencies,
    build_units,
)
from ctenex.domain.persistence.tables import ContractRow, Country
from ctenex.settings.application import get_app_settings


def limit_order(
    trader_id: UUID,
    side: OrderSide,
    price: str,
    quantity: str = "10",
    contract: ContractCode = ContractCode.UK_BL_MAR_25,
):
    return Order(
        id=uuid4(),
        contract_id=contract,
        trader_id=trader_id,
        side=side,
        type=OrderType.LIMIT,
        price=Decimal(price),
        quantity=Decimal(quantity),
        placed_at=datetime.now(UTC),
    )


def market_order(
    trader_id: UUID,
    side: OrderSide,
    quantity: str = "10",
    contract: ContractCode = ContractCode.UK_BL_MAR_25,
):
    return Order(
        id=uuid4(),
        contract_id=contract,
        trader_id=trader_id,
        side=side,
        type=OrderType.MARKET,
        quantity=Decimal(quantity),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def limit_buy_order():
    return Order(
        id=UUID("655889cb-b7c8-47f9-a302-cf9673f21445"),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=UUID("a0130b4b-5f77-4703-9a18-1af5a87cc8eb"),
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        price=Decimal("100.0"),
        quantity=Decimal("10.0"),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def limit_sell_order():
    return Order(
        id=UUID("7a89806f-4435-47b5-b475-ff535d1c4bc9"),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=UUID("fe4f4479-6740-4103-9fb4-13f562b52b85"),
        side=OrderSide.SELL,
        type=OrderType.LIMIT,
        price=Decimal("100.0"),
        quantity=Decimal("10.0"),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def second_limit_sell_order():
    return Order(
        id=UUID("7ec5a9b7-fc70-4056-802a-b466b5f6a162"),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=UUID("fe4f4479-6740-4103-9fb4-13f562b52b85"),
        side=OrderSide.SELL,
        type=OrderType.LIMIT,
        price=Decimal("100.0"),
        quantity=Decimal("15.0"),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def market_buy_order():
    return Order(
        id=uuid4(),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=uuid4(),
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        quantity=Decimal("10.0"),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def second_market_buy_order():
    return Order(
        id=uuid4(),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=uuid4(),
        side=OrderSide.BUY,
        type=OrderType.MARKET,
        quantity=Decimal("15.0"),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def market_sell_order():
    return Order(
        id=uuid4(),
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=uuid4(),
        side=OrderSide.SELL,
        type=OrderType.MARKET,
        quantity=Decimal("5.0"),
        placed_at=datetime.now(UTC),
    )


@pytest_asyncio.fixture
async def supported_contract_gb(setup_and_teardown_db):
    engine = create_custom_engine(str(get_app_settings().db.uri))
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        session.add(
            Country(
                country_id="GB",
                name="United Kingdom",
            )
        )
        session.add_all([*build_units(), *build_currencies()])
        await session.commit()

    supported_contract = ContractRow(
        id=uuid4(),
        contract_id=ContractCode.UK_BL_MAR_25,
        commodity=Commodity.POWER,
        delivery_period=DeliveryPeriod.HOURLY,
        contract_size=Decimal("1.0"),
        location="GB",
        quantity_unit="MW",
        currency="GBP",
        start_date=datetime(2025, 3, 1),
        end_date=datetime(2025, 3, 2),
        tick_size=Decimal("0.01"),
    )

    async with session_factory() as session:
        session.add(supported_contract)
        await session.commit()
        await session.refresh(supported_contract)

    await engine.dispose()
    return supported_contract


@pytest_asyncio.fixture
async def supported_contracts(setup_and_teardown_db):
    """Every contract the exchange lists, with its country, as `init_db` seeds them."""
    engine = create_custom_engine(str(get_app_settings().db.uri))
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        session.add_all([*build_countries(), *build_units(), *build_currencies()])
        await session.commit()
    async with session_factory() as session:
        session.add_all(build_contracts())
        await session.commit()

    await engine.dispose()


# Route testing


@pytest.fixture
def stateful_client() -> Iterator[TestClient]:
    with TestClient(
        app=create_app(
            lifespan=lifespan,
            routers=[status_router, stateful_exchange_router],
        )
    ) as client:
        yield client


@pytest.fixture
def stateless_client(setup_and_teardown_db) -> Iterator[TestClient]:
    with TestClient(
        app=create_app(
            lifespan=stateless_lifespan,
            routers=[status_router, stateless_exchange_router],
        )
    ) as client:
        yield client
