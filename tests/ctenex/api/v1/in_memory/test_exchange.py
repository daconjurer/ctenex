from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import (
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.order_book.order.schemas import OrderAddRequest
from tests.fixtures.db import async_session, engine, setup_and_teardown_db  # noqa F401
from tests.fixtures.domain import client_for_stateful_app as client  # noqa F401
from tests.fixtures.domain import (
    limit_buy_order,  # noqa F401
    limit_sell_order,  # noqa F401
    second_limit_sell_order,  # noqa F401
)


class TestOrdersController:
    def setup_method(self):
        self.url = "/orders"

    # POST /orders

    def test_add_limit_buy_order(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )

        # test
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] == str(order_request.price)
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == OpenOrderStatus.OPEN
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_limit_sell_order(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("10.0"),
        )

        # test
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] == str(order_request.price)
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == OpenOrderStatus.OPEN
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_market_buy_order(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.0"),
        )

        # test
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] == order_request.price
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == OpenOrderStatus.OPEN
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_market_sell_order(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("10.0"),
        )

        # test
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] == order_request.price
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == OpenOrderStatus.OPEN
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_limit_sell_order_matches_existing_buy_order(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        buy_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("10.0"),
        )
        sell_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b214"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("5.0"),
        )

        # test
        client.post(url=self.url, json=jsonable_encoder(buy_request))
        response = client.post(url=self.url, json=jsonable_encoder(sell_request))

        # validation
        payload = response.json()

        assert response.status_code == 200
        assert payload["status"] == ProcessedOrderStatus.FILLED
        assert Decimal(payload["remaining_quantity"]) == Decimal("0")
        assert len(payload["trades"]) == 1
        assert Decimal(payload["trades"][0]["quantity"]) == Decimal("5")
        assert Decimal(payload["trades"][0]["price"]) == Decimal("100")

    # GET /orders

    def test_get_orders(
        self,
        client: TestClient,  # noqa F811
    ):
        # setup
        order_request_1 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.0"),
            quantity=Decimal("10.0"),
        )
        order_request_2 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("101.0"),
            quantity=Decimal("10.0"),
        )
        order_request_3 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("12.0"),
        )

        # test

        # 2 limit buy orders, with the second one having a higher price
        # therefore becoming the top of the book (best bid)
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request_1),
        )
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request_2),
        )

        # 1 market sell order, matched with the top of the book (best bid)
        # for 10 MW and with the second best bid for the remaining 2 MW
        response = client.post(
            url=self.url,
            json=jsonable_encoder(order_request_3),
        )

        response = client.get(
            url=self.url,
            params={"contract_id": "UK-BL-MAR-25"},
        )

        # validation
        payload = response.json()

        assert response.status_code == 200
        assert len(payload) == 1
        assert payload[0]["trader_id"] == str(order_request_1.trader_id)
        assert payload[0]["contract_id"] == order_request_1.contract_id
        assert payload[0]["side"] == order_request_1.side
        assert payload[0]["type"] == order_request_1.type
        assert payload[0]["price"] == str(order_request_1.price)
        assert payload[0]["quantity"] == str(order_request_1.quantity)
        assert payload[0]["status"] == OpenOrderStatus.PARTIALLY_FILLED


class TestOrderValidation:
    @pytest.mark.parametrize(
        "overrides",
        [
            {"contract_id": "NOPE"},
            {"quantity": "0"},
            {"quantity": "-1"},
            {"price": "0"},
            {"price": "-1"},
            {"quantity": "1.5"},  # contract size is 1
            {"price": None},
            {"price": "100.005"},  # tick size is 0.01
        ],
    )
    def test_invalid_order_is_rejected(
        self,
        client: TestClient,  # noqa F811
        overrides: dict,
    ):
        # setup
        payload = {
            "contract_id": ContractCode.UK_BL_MAR_25,
            "trader_id": "391d8651-5ef8-4d17-9a0c-43c96c29b213",
            "side": OrderSide.BUY,
            "type": OrderType.LIMIT,
            "price": "100.00",
            "quantity": "10",
            **overrides,
        }

        # test
        response = client.post("/orders", json=jsonable_encoder(payload))

        # validation
        assert response.status_code == 422
