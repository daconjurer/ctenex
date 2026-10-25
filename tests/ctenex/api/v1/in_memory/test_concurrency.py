from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import OrderSide, OrderType
from ctenex.domain.order_book.order.schemas import OrderAddRequest

RESTING = 200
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


def test_concurrent_market_buys_never_fill_a_resting_order_twice(
    stateful_client: TestClient,
):
    # Setup
    for _ in range(RESTING):
        _post(stateful_client, OrderSide.SELL, OrderType.LIMIT, Decimal("100.00"))

    # Test: as many market buys as resting sells, from several clients at once
    with ThreadPoolExecutor(CLIENTS) as pool:
        responses = list(
            pool.map(
                lambda _: _post(stateful_client, OrderSide.BUY, OrderType.MARKET),
                range(RESTING),
            )
        )

    # Validation
    assert [r.status_code for r in responses] == [200] * RESTING
    trades = [t for r in responses for t in r.json()["trades"]]
    filled_by_sell = Counter(t["sell_order_id"] for t in trades)
    assert len(trades) == RESTING
    assert set(filled_by_sell.values()) == {1}, "a resting order was filled twice"
