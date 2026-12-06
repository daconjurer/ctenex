from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ctenex.api.main import app
from ctenex.core.db.async_session import create_custom_engine
from ctenex.domain.commands import PlaceLimitOrder, PlaceMarketOrder, PlaceOrder
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, LimitOrder
from ctenex.domain.enums import CommandKind, Commodity, DeliveryPeriod, OrderSide
from ctenex.domain.outcomes import PlaceOrderOutcome
from ctenex.domain.persistence.tables import (
    CommandRow,
    ContractRow,
    Country,
    OrderRow,
)
from ctenex.seed import (
    UK_BL_MAR_25,
    build_contracts,
    build_countries,
    build_currencies,
    build_units,
)
from ctenex.settings.application import get_app_settings

# Ids for orders built outside a dispatcher: unique across every contract, so unique
# within each as the dispatcher's sequences are
_ids = count(1)


async def discard(*_: object) -> None:
    """A dispatcher's persistence for tests that store nothing."""


def place_limit(
    trader_id: UUID,
    side: OrderSide,
    price: str,
    quantity: str = "10",
    contract: ContractId = UK_BL_MAR_25,
) -> PlaceLimitOrder:
    return PlaceLimitOrder(
        contract_id=contract,
        trader_id=trader_id,
        side=side,
        price=Decimal(price),
        quantity=Decimal(quantity),
    )


def place_market(
    trader_id: UUID,
    side: OrderSide,
    quantity: str = "10",
    contract: ContractId = UK_BL_MAR_25,
) -> PlaceMarketOrder:
    return PlaceMarketOrder(
        contract_id=contract,
        trader_id=trader_id,
        side=side,
        quantity=Decimal(quantity),
    )


def place(engine: MatchingEngine, command: PlaceOrder) -> PlaceOrderOutcome:
    """Place `command` as the dispatcher would, with a fresh sequence and the time now."""
    return engine.place_order(
        command,
        sequence=next(_ids),
        placed_at=datetime.now(UTC),
    )


def journaled(*orders: OrderRow) -> list[CommandRow | OrderRow]:
    """`orders` with the place commands that would have stored them, to add together.

    An order is stored only with its command, as the writer stores it.
    """
    commands = [
        CommandRow(
            contract_id=order.contract_id,
            sequence=order.id,
            at=order.placed_at,
            engine_version=MatchingEngine.VERSION,
            kind=CommandKind.PLACE,
            trader_id=order.trader_id,
            side=order.side,
            type=order.type,
            price=order.price,
            quantity=order.quantity,
        )
        for order in orders
    ]
    return [*commands, *orders]


def limit_order(
    trader_id: UUID,
    side: OrderSide,
    price: str,
    quantity: str = "10",
    contract: ContractId = UK_BL_MAR_25,
) -> LimitOrder:
    """A limit order as it rests, open with nothing filled, for code below the engine."""
    return LimitOrder(
        id=next(_ids),
        contract_id=contract,
        trader_id=trader_id,
        side=side,
        price=Decimal(price),
        quantity=Decimal(quantity),
        remaining_quantity=Decimal(quantity),
        placed_at=datetime.now(UTC),
    )


@pytest.fixture
def limit_buy_order() -> LimitOrder:
    return limit_order(
        UUID("a0130b4b-5f77-4703-9a18-1af5a87cc8eb"),
        OrderSide.BUY,
        "100",
    )


@pytest.fixture
def limit_sell_order() -> LimitOrder:
    return limit_order(
        UUID("fe4f4479-6740-4103-9fb4-13f562b52b85"),
        OrderSide.SELL,
        "100",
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
            ),
        )
        session.add_all([*build_units(), *build_currencies()])
        await session.commit()

    supported_contract = ContractRow(
        id=uuid4(),
        contract_id=UK_BL_MAR_25,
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
def client(setup_and_teardown_db) -> Iterator[TestClient]:
    """The app as `ctenex.api.main` serves it, against the test database."""
    with TestClient(app) as client:
        yield client
