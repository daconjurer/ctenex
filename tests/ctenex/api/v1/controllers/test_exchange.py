from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from ctenex.api.v1.schemas.order import OrderAddRequest
from ctenex.domain.contracts import ContractCode
from ctenex.domain.enums import (
    Commodity,
    DeliveryPeriod,
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.persistence.reader import ContractReader

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db")


@pytest.mark.usefixtures("supported_contract_gb")
class TestOrdersController:
    def setup_method(self):
        self.url = "/orders"

    # POST /orders

    def test_add_limit_buy_order(
        self,
        stateless_client: TestClient,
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
        response = stateless_client.post(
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
        stateless_client: TestClient,
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )

        # test
        response = stateless_client.post(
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
        stateless_client: TestClient,
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        response = stateless_client.post(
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
        assert payload["status"] == ProcessedOrderStatus.CANCELLED
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_market_sell_order(
        self,
        stateless_client: TestClient,
    ):
        # setup
        order_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        response = stateless_client.post(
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
        assert payload["status"] == ProcessedOrderStatus.CANCELLED
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_limit_sell_order_matches_existing_buy_order(
        self,
        stateless_client: TestClient,
    ):
        # setup
        buy_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )
        sell_request = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b214"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("5.00"),
        )

        # test
        stateless_client.post(url=self.url, json=jsonable_encoder(buy_request))
        response = stateless_client.post(
            url=self.url, json=jsonable_encoder(sell_request)
        )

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
        stateless_client: TestClient,
    ):
        # setup
        order_request_1 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )
        order_request_2 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("101.00"),
            quantity=Decimal("10.00"),
        )
        order_request_3 = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("fe4f4479-6740-4103-9fb4-13f562b52b85"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("12.00"),
        )

        # test

        # 2 limit buy orders, with the second one having a higher price
        # therefore becoming the top of the book (best bid)
        response = stateless_client.post(
            url=self.url,
            json=jsonable_encoder(order_request_1),
        )
        response = stateless_client.post(
            url=self.url,
            json=jsonable_encoder(order_request_2),
        )

        # 1 market sell order, matched with the top of the book (best bid)
        # for 10 MW and with the second best bid for the remaining 2 MW
        response = stateless_client.post(
            url=self.url,
            json=jsonable_encoder(order_request_3),
        )

        response = stateless_client.get(
            url=self.url,
            params={"contract_id": "UK-BL-MAR-25"},
        )

        # validation
        payload = response.json()

        assert response.status_code == 200
        assert len(payload) == 3

        orders_by_price = {order["price"]: order for order in payload}
        assert orders_by_price.keys() == {"101.00", "100.00", None}

        # Best bid (101.00) is fully filled first
        order_101 = orders_by_price[str(order_request_2.price)]
        assert order_101["trader_id"] == str(order_request_2.trader_id)
        assert order_101["contract_id"] == order_request_2.contract_id
        assert order_101["side"] == order_request_2.side
        assert order_101["type"] == order_request_2.type
        assert order_101["quantity"] == str(order_request_2.quantity)
        assert order_101["status"] == ProcessedOrderStatus.FILLED
        assert order_101["remaining_quantity"] == "0.00"

        # Second-best bid (100.00) is partially filled with the remaining 2 MW
        order_100 = orders_by_price[str(order_request_1.price)]
        assert order_100["trader_id"] == str(order_request_1.trader_id)
        assert order_100["contract_id"] == order_request_1.contract_id
        assert order_100["side"] == order_request_1.side
        assert order_100["type"] == order_request_1.type
        assert order_100["quantity"] == str(order_request_1.quantity)
        assert order_100["status"] == OpenOrderStatus.PARTIALLY_FILLED
        assert order_100["remaining_quantity"] == "8.00"

        # Market sell order is fully filled, and carries no price
        market_order = orders_by_price[None]
        assert market_order["trader_id"] == str(order_request_3.trader_id)
        assert market_order["contract_id"] == order_request_3.contract_id
        assert market_order["side"] == order_request_3.side
        assert market_order["type"] == order_request_3.type
        assert market_order["quantity"] == str(order_request_3.quantity)
        assert market_order["status"] == ProcessedOrderStatus.FILLED
        assert market_order["remaining_quantity"] == "0.00"

    def test_market_order_is_stored_without_a_price(
        self,
        stateless_client: TestClient,
    ):
        # setup
        market_order = OrderAddRequest(
            contract_id=ContractCode.UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        posted = stateless_client.post(self.url, json=jsonable_encoder(market_order))
        stored = stateless_client.get(f"{self.url}/{posted.json()['id']}")

        # validation
        assert stored.status_code == 200
        assert stored.json()["price"] is None

    def test_price_filter_leaves_out_orders_without_a_price(
        self,
        stateless_client: TestClient,
    ):
        # setup: a limit sell at 100 and a market buy that fills against it
        for trader, side, type, price in (
            (
                "391d8651-5ef8-4d17-9a0c-43c96c29b213",
                OrderSide.SELL,
                OrderType.LIMIT,
                "100.00",
            ),
            (
                "fe4f4479-6740-4103-9fb4-13f562b52b85",
                OrderSide.BUY,
                OrderType.MARKET,
                None,
            ),
        ):
            payload = {
                "contract_id": ContractCode.UK_BL_MAR_25,
                "trader_id": trader,
                "side": side,
                "type": type,
                "quantity": "10",
            }
            if price:
                payload["price"] = price
            assert stateless_client.post(self.url, json=payload).status_code == 200

        # test
        everything = stateless_client.get(self.url).json()
        priced = stateless_client.get(self.url, params={"price": "100.00"}).json()

        # validation
        assert {o["price"] for o in everything} == {"100.00", None}
        assert [o["price"] for o in priced] == ["100.00"]

    def test_get_orders_filtered_by_trader(
        self,
        stateless_client: TestClient,
    ):
        # setup
        trader_1 = "391d8651-5ef8-4d17-9a0c-43c96c29b213"
        trader_2 = "fe4f4479-6740-4103-9fb4-13f562b52b85"
        for trader, price in ((trader_1, "100.00"), (trader_2, "90.00")):
            response = stateless_client.post(
                self.url,
                json={
                    "contract_id": ContractCode.UK_BL_MAR_25,
                    "trader_id": trader,
                    "side": OrderSide.BUY,
                    "type": OrderType.LIMIT,
                    "price": price,
                    "quantity": "10",
                },
            )
            assert response.status_code == 200

        # test
        response = stateless_client.get(self.url, params={"trader_id": trader_1})

        # validation
        assert response.status_code == 200
        orders = response.json()
        assert len(orders) == 1
        assert orders[0]["trader_id"] == trader_1

    @pytest.mark.filterwarnings("error")
    @pytest.mark.parametrize(
        "param, value",
        [
            ("side", "buy"),
            ("type", "limit"),
            ("status", "open"),
        ],
    )
    def test_get_orders_filtered_by_enum(
        self,
        stateless_client: TestClient,
        param: str,
        value: str,
    ):
        # setup
        trader = "391d8651-5ef8-4d17-9a0c-43c96c29b213"
        for side in (OrderSide.BUY, OrderSide.SELL):
            response = stateless_client.post(
                self.url,
                json={
                    "contract_id": ContractCode.UK_BL_MAR_25,
                    "trader_id": trader,
                    "side": side,
                    "type": OrderType.LIMIT,
                    "price": "100.00" if side == OrderSide.BUY else "110.00",
                    "quantity": "10",
                },
            )
            assert response.status_code == 200

        # test
        response = stateless_client.get(self.url, params={param: value})

        # validation
        assert response.status_code == 200
        orders = response.json()
        assert orders
        assert all(order[param] == value for order in orders)
        if param == "side":
            assert len(orders) == 1


class TestContractsController:
    def setup_method(self):
        self.url = "/supported-contracts"

    async def test_get_supported_contracts_one_element(
        self,
        stateless_client: TestClient,
        supported_contract_gb,
    ):
        response = stateless_client.get(
            url=self.url,
        )

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["contract_id"] == ContractCode.UK_BL_MAR_25
        assert response.json()[0]["commodity"] == Commodity.POWER
        assert response.json()[0]["delivery_period"] == DeliveryPeriod.HOURLY
        assert response.json()[0]["location"] == "GB"
        assert response.json()[0]["quantity_unit"] == "MW"
        assert response.json()[0]["currency"] == "GBP"
        assert response.json()[0]["contract_size"] == "1.00"
        assert response.json()[0]["tick_size"] == "0.01"
        assert response.json()[0]["start_date"] == "2025-03-01T00:00:00"
        assert response.json()[0]["end_date"] == "2025-03-02T00:00:00"

    async def test_get_supported_contracts_empty(
        self,
        stateless_client: TestClient,
    ):
        response = stateless_client.get(
            url=self.url,
        )

        assert response.status_code == 200
        assert len(response.json()) == 0


class TestOrderValidation:
    def setup_method(self):
        self.url = "/orders"

    def _order_payload(self, **overrides) -> dict:
        payload = {
            "contract_id": ContractCode.UK_BL_MAR_25,
            "trader_id": "391d8651-5ef8-4d17-9a0c-43c96c29b213",
            "side": OrderSide.BUY,
            "type": OrderType.LIMIT,
            "price": "100.00",
            "quantity": "10",
        }
        return jsonable_encoder({**payload, **overrides})

    @pytest.mark.usefixtures("supported_contract_gb")
    @pytest.mark.parametrize(
        "overrides",
        [
            {"quantity": "0"},
            {"quantity": "-1"},
            {"quantity": "1.5"},  # contract size is 1
            {"price": "0"},
            {"price": "-1"},
            {"price": None},
            {"price": "100.005"},  # tick size is 0.01
        ],
    )
    def test_invalid_order_is_rejected(
        self,
        stateless_client: TestClient,
        overrides: dict,
    ):
        # setup
        payload = self._order_payload(**overrides)

        # test
        response = stateless_client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_unknown_contract_is_rejected(
        self,
        stateless_client: TestClient,
    ):
        # setup
        payload = self._order_payload(contract_id="NOPE")

        # test
        response = stateless_client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422
        assert "NOPE" in response.json()["detail"]

    def test_contract_missing_from_db_is_rejected(
        self,
        stateless_client: TestClient,
    ):
        # setup
        payload = self._order_payload()

        # test
        response = stateless_client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_order_does_not_query_contracts(
        self,
        stateless_client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        # setup
        def fail(*args, **kwargs):
            raise AssertionError("contracts must come from the startup registry")

        monkeypatch.setattr(ContractReader, "get_by", fail)
        monkeypatch.setattr(ContractReader, "get_many", fail)

        # test
        response = stateless_client.post(self.url, json=self._order_payload())

        # validation
        assert response.status_code == 200

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_unknown_contract_does_not_query_contracts(
        self,
        stateless_client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        # setup
        def fail(*args, **kwargs):
            raise AssertionError("contracts must come from the startup registry")

        monkeypatch.setattr(ContractReader, "get_by", fail)
        monkeypatch.setattr(ContractReader, "get_many", fail)

        # test
        response = stateless_client.post(
            self.url, json=self._order_payload(contract_id="NOPE")
        )

        # validation
        assert response.status_code == 422


@pytest.mark.usefixtures("supported_contract_gb")
class TestOrderLifecycle:
    def _place(
        self, stateless_client, side, price="100.00", quantity="10", trader=None
    ):
        response = stateless_client.post(
            "/orders",
            json={
                "contract_id": ContractCode.UK_BL_MAR_25,
                "trader_id": trader or "391d8651-5ef8-4d17-9a0c-43c96c29b213",
                "side": side,
                "type": OrderType.LIMIT,
                "price": price,
                "quantity": quantity,
            },
        )
        assert response.status_code == 200
        return response.json()

    # GET /orders/{order_id}

    def test_get_order(self, stateless_client: TestClient):
        # setup
        placed = self._place(stateless_client, OrderSide.BUY)

        # test
        response = stateless_client.get(f"/orders/{placed['id']}")

        # validation
        assert response.status_code == 200
        assert response.json()["id"] == placed["id"]

    def test_get_unknown_order(self, stateless_client: TestClient):
        # test
        response = stateless_client.get(f"/orders/{uuid4()}")

        # validation
        assert response.status_code == 404

    # DELETE /orders/{order_id}

    def test_cancel_order(self, stateless_client: TestClient):
        # setup
        placed = self._place(stateless_client, OrderSide.BUY)

        # test
        response = stateless_client.delete(f"/orders/{placed['id']}")

        # validation
        assert response.status_code == 200
        assert response.json()["status"] == ProcessedOrderStatus.CANCELLED
        assert response.json()["cancel_reason"] == "user"
        stored = stateless_client.get(f"/orders/{placed['id']}").json()
        assert stored["cancel_reason"] == "user"

    def test_cancelled_order_is_not_matched(self, stateless_client: TestClient):
        # setup
        placed = self._place(stateless_client, OrderSide.BUY)
        stateless_client.delete(f"/orders/{placed['id']}")

        # test
        sell = self._place(
            stateless_client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # validation
        assert sell["trades"] == []
        assert sell["status"] == OpenOrderStatus.OPEN

    def test_cancel_unknown_order(self, stateless_client: TestClient):
        # test
        response = stateless_client.delete(f"/orders/{uuid4()}")

        # validation
        assert response.status_code == 404

    def test_cancel_filled_order_is_rejected(self, stateless_client: TestClient):
        # setup
        buy = self._place(stateless_client, OrderSide.BUY)
        self._place(
            stateless_client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # test
        response = stateless_client.delete(f"/orders/{buy['id']}")

        # validation
        assert response.status_code == 409
        assert stateless_client.get("/trades", params={"order_id": buy["id"]}).json()

    # GET /trades

    def test_get_trades_by_order(self, stateless_client: TestClient):
        # setup
        buy = self._place(stateless_client, OrderSide.BUY)
        sell = self._place(
            stateless_client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # test
        response = stateless_client.get("/trades", params={"order_id": sell["id"]})

        # validation
        assert response.status_code == 200
        trades = response.json()
        assert len(trades) == 1
        assert trades[0]["buy_order_id"] == buy["id"]
        assert trades[0]["sell_order_id"] == sell["id"]
        assert Decimal(trades[0]["quantity"]) == Decimal("10")

    # Self-trade prevention and failure handling, through the dispatcher

    def test_an_order_reaching_the_traders_own_order_is_cancelled(
        self, stateless_client: TestClient
    ):
        # setup
        own = self._place(stateless_client, OrderSide.SELL)

        # test
        incoming = self._place(stateless_client, OrderSide.BUY)

        # validation
        assert incoming["status"] == ProcessedOrderStatus.CANCELLED
        assert incoming["trades"] == []
        assert incoming["cancel_reason"] == "self_trade"
        stored = stateless_client.get(f"/orders/{incoming['id']}").json()
        assert stored["cancel_reason"] == "self_trade"
        resting = stateless_client.get(f"/orders/{own['id']}").json()
        assert resting["status"] == OpenOrderStatus.OPEN
        assert resting["cancel_reason"] is None

    def test_a_halted_contract_refuses_writes_with_a_503(
        self, stateless_client: TestClient
    ):
        # setup: the next persist fails, as a database outage would make it
        async def failing_persist(_):
            raise ConnectionError("database is down")

        stateless_client.app.state.exchange.dispatcher.persist = failing_persist  # type: ignore[attr-defined]
        with pytest.raises(ConnectionError):
            self._place(stateless_client, OrderSide.BUY)

        # test
        response = stateless_client.post(
            "/orders",
            json={
                "contract_id": ContractCode.UK_BL_MAR_25,
                "trader_id": "391d8651-5ef8-4d17-9a0c-43c96c29b213",
                "side": OrderSide.BUY,
                "type": OrderType.LIMIT,
                "price": "100.00",
                "quantity": "10",
            },
        )

        # validation
        assert response.status_code == 503


@pytest.mark.usefixtures("supported_contracts")
class TestSeveralContracts:
    def _post(self, client: TestClient, contract: ContractCode, side, price, quantity):
        return client.post(
            "/orders",
            json={
                "contract_id": contract,
                "trader_id": str(uuid4()),
                "side": side,
                "type": OrderType.LIMIT,
                "price": price,
                "quantity": quantity,
            },
        )

    def test_a_crossing_order_on_another_contract_does_not_trade(
        self, stateless_client: TestClient
    ):
        # setup
        sell = self._post(
            stateless_client, ContractCode.UK_BL_MAR_25, OrderSide.SELL, "100.00", "5"
        )

        # test
        buy = self._post(
            stateless_client, ContractCode.DE_BL_MAR_25, OrderSide.BUY, "100.00", "5"
        )

        # validation
        assert buy.status_code == 200
        assert buy.json()["trades"] == []
        assert buy.json()["status"] == OpenOrderStatus.OPEN
        resting = stateless_client.get(
            "/orders", params={"contract_id": ContractCode.UK_BL_MAR_25.value}
        ).json()
        assert [o["id"] for o in resting] == [sell.json()["id"]]

    def test_each_contract_enforces_its_own_tick_and_size(
        self, stateless_client: TestClient
    ):
        # test: 100.01 is a tick for the UK contracts only, 3 is a lot for the March ones
        statuses = {
            "tick on UK": self._post(
                stateless_client,
                ContractCode.UK_BL_MAR_25,
                OrderSide.BUY,
                "100.01",
                "5",
            ).status_code,
            "tick on DE": self._post(
                stateless_client,
                ContractCode.DE_BL_MAR_25,
                OrderSide.BUY,
                "100.01",
                "5",
            ).status_code,
            "size on Q2": self._post(
                stateless_client, ContractCode.UK_BL_Q2_25, OrderSide.BUY, "100.05", "3"
            ).status_code,
            "size on DE": self._post(
                stateless_client,
                ContractCode.DE_BL_MAR_25,
                OrderSide.BUY,
                "100.05",
                "3",
            ).status_code,
        }

        # validation
        assert statuses == {
            "tick on UK": 200,
            "tick on DE": 422,
            "size on Q2": 422,
            "size on DE": 200,
        }
