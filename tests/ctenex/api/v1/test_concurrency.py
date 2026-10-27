import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from ctenex.api.v1.schemas.order import OrderAddRequest
from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import OrderSide, OrderType
from ctenex.domain.persistence.tables import OrderRow, TradeRow
from ctenex.settings.application import get_app_settings

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db", "supported_contract_gb")

RESTING = 50
CLIENTS = 8


def _post(client: TestClient, side: OrderSide, order_type: OrderType, price=None):
    request = OrderAddRequest(
        contract_id=ContractCode.UK_BL_MAR_25,
        trader_id=uuid4(),
        side=side,
        type=order_type,
        price=price,
        quantity=Decimal("1.00"),
    )
    return client.post("/orders", json=jsonable_encoder(request))


def _stored() -> tuple[int, int]:
    # Its own engine and loop: the app's pool belongs to the loop the client runs it on
    async def count() -> tuple[int, int]:
        engine = create_async_engine(str(get_app_settings().db.uri), poolclass=NullPool)
        async with engine.connect() as conn:
            filled = await conn.scalar(
                select(func.count())
                .select_from(OrderRow)
                .where(OrderRow.status == "filled")
            )
            trades = await conn.scalar(select(func.count()).select_from(TradeRow))
        await engine.dispose()
        return filled or 0, trades or 0

    return asyncio.run(count())


def test_concurrent_market_buys_never_fill_a_resting_order_twice(
    stateless_client: TestClient,
):
    # Setup
    for _ in range(RESTING):
        _post(stateless_client, OrderSide.SELL, OrderType.LIMIT, Decimal("100.00"))

    # Test: as many market buys as resting sells, from several clients at once
    with ThreadPoolExecutor(CLIENTS) as pool:
        responses = list(
            pool.map(
                lambda _: _post(stateless_client, OrderSide.BUY, OrderType.MARKET),
                range(RESTING),
            )
        )

    # Validation: the responses, and what Postgres ended up holding
    assert [r.status_code for r in responses] == [200] * RESTING
    trades = [t for r in responses for t in r.json()["trades"]]
    filled_by_sell = Counter(t["sell_order_id"] for t in trades)
    assert len(trades) == RESTING
    assert set(filled_by_sell.values()) == {1}, "a resting order was filled twice"
    filled, stored_trades = _stored()
    assert stored_trades == RESTING
    assert filled == 2 * RESTING
