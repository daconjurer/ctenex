from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from pydantic_core import to_jsonable_python

from ctenex.domain.commands import PlaceLimitOrder, PlaceMarketOrder
from ctenex.domain.engine.models import ContractId
from ctenex.domain.enums import (
    Commodity,
    DeliveryPeriod,
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
from ctenex.domain.persistence.reader import ContractReader
from ctenex.seed import DE_BL_MAR_25, UK_BL_MAR_25, UK_BL_Q2_25

pytestmark = pytest.mark.usefixtures("setup_and_teardown_db")


def _order_url(order: dict) -> str:
    """Where an order placed through the API lives: ids are unique per contract."""
    return f"/v1/contracts/{order['contract_id']}/orders/{order['id']}"


def _order_key(order: dict) -> dict[str, str]:
    return {"contract_id": order["contract_id"], "order_id": order["id"]}


@pytest.mark.usefixtures("supported_contract_gb")
class TestOrdersController:
    def setup_method(self):
        self.url = "/v1/orders"

    # POST /orders

    def test_add_limit_buy_order(
        self,
        client: TestClient,
    ):
        # setup
        order_request = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )

        # test
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request),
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
        client: TestClient,
    ):
        # setup
        order_request = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )

        # test
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request),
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
        client: TestClient,
    ):
        # setup
        order_request = PlaceMarketOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] is None
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == ProcessedOrderStatus.CANCELLED
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_market_sell_order(
        self,
        client: TestClient,
    ):
        # setup
        order_request = PlaceMarketOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request),
        )

        # validation
        payload = response.json()

        assert response.status_code == 200

        assert isinstance(UUID(payload["id"]), UUID)
        assert payload["trader_id"] == str(order_request.trader_id)
        assert payload["contract_id"] == order_request.contract_id
        assert payload["side"] == order_request.side
        assert payload["type"] == order_request.type
        assert payload["price"] is None
        assert payload["quantity"] == str(order_request.quantity)
        assert payload["status"] == ProcessedOrderStatus.CANCELLED
        assert payload["remaining_quantity"] == str(order_request.quantity)
        assert payload["trades"] == []

    def test_add_limit_sell_order_matches_existing_buy_order(
        self,
        client: TestClient,
    ):
        # setup
        buy_request = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )
        sell_request = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b214"),
            side=OrderSide.SELL,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("5.00"),
        )

        # test
        client.post(url=self.url, json=to_jsonable_python(buy_request))
        response = client.post(url=self.url, json=to_jsonable_python(sell_request))

        # validation
        payload = response.json()

        assert response.status_code == 200
        assert payload["status"] == ProcessedOrderStatus.FILLED
        assert Decimal(payload["remaining_quantity"]) == Decimal(0)
        assert len(payload["trades"]) == 1
        assert Decimal(payload["trades"][0]["quantity"]) == Decimal(5)
        assert Decimal(payload["trades"][0]["price"]) == Decimal(100)

    # GET /orders

    def test_get_orders(
        self,
        client: TestClient,
    ):
        # setup
        order_request_1 = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("100.00"),
            quantity=Decimal("10.00"),
        )
        order_request_2 = PlaceLimitOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.LIMIT,
            price=Decimal("101.00"),
            quantity=Decimal("10.00"),
        )
        order_request_3 = PlaceMarketOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("fe4f4479-6740-4103-9fb4-13f562b52b85"),
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            quantity=Decimal("12.00"),
        )

        # test

        # 2 limit buy orders, with the second one having a higher price
        # therefore becoming the top of the book (best bid)
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request_1),
        )
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request_2),
        )

        # 1 market sell order, matched with the top of the book (best bid)
        # for 10 MW and with the second best bid for the remaining 2 MW
        response = client.post(
            url=self.url,
            json=to_jsonable_python(order_request_3),
        )

        response = client.get(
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
        client: TestClient,
    ):
        # setup
        market_order = PlaceMarketOrder(
            contract_id=UK_BL_MAR_25,
            trader_id=UUID("391d8651-5ef8-4d17-9a0c-43c96c29b213"),
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            quantity=Decimal("10.00"),
        )

        # test
        posted = client.post(self.url, json=to_jsonable_python(market_order))
        stored = client.get(_order_url(posted.json()))

        # validation
        assert stored.status_code == 200
        assert stored.json()["price"] is None

    def test_price_filter_leaves_out_orders_without_a_price(
        self,
        client: TestClient,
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
                "contract_id": UK_BL_MAR_25,
                "trader_id": trader,
                "side": side,
                "type": type,
                "quantity": "10",
            }
            if price:
                payload["price"] = price
            assert client.post(self.url, json=payload).status_code == 200

        # test
        everything = client.get(self.url).json()
        priced = client.get(self.url, params={"price": "100.00"}).json()

        # validation
        assert {o["price"] for o in everything} == {"100.00", None}
        assert [o["price"] for o in priced] == ["100.00"]

    def test_get_orders_filtered_by_trader(
        self,
        client: TestClient,
    ):
        # setup
        trader_1 = "391d8651-5ef8-4d17-9a0c-43c96c29b213"
        trader_2 = "fe4f4479-6740-4103-9fb4-13f562b52b85"
        for trader, price in ((trader_1, "100.00"), (trader_2, "90.00")):
            response = client.post(
                self.url,
                json={
                    "contract_id": UK_BL_MAR_25,
                    "trader_id": trader,
                    "side": OrderSide.BUY,
                    "type": OrderType.LIMIT,
                    "price": price,
                    "quantity": "10",
                },
            )
            assert response.status_code == 200

        # test
        response = client.get(self.url, params={"trader_id": trader_1})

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
        client: TestClient,
        param: str,
        value: str,
    ):
        # setup
        trader = "391d8651-5ef8-4d17-9a0c-43c96c29b213"
        for side in (OrderSide.BUY, OrderSide.SELL):
            response = client.post(
                self.url,
                json={
                    "contract_id": UK_BL_MAR_25,
                    "trader_id": trader,
                    "side": side,
                    "type": OrderType.LIMIT,
                    "price": "100.00" if side == OrderSide.BUY else "110.00",
                    "quantity": "10",
                },
            )
            assert response.status_code == 200

        # test
        response = client.get(self.url, params={param: value})

        # validation
        assert response.status_code == 200
        orders = response.json()
        assert orders
        assert all(order[param] == value for order in orders)
        if param == "side":
            assert len(orders) == 1

    def _place_buys(self, client: TestClient, count: int) -> list[str]:
        """Resting buys at falling prices, so none matches; their ids in placing order."""
        ids = []
        for i in range(count):
            response = client.post(
                self.url,
                json={
                    "contract_id": UK_BL_MAR_25,
                    "trader_id": str(uuid4()),
                    "side": OrderSide.BUY,
                    "type": OrderType.LIMIT,
                    "price": str(100 - i),
                    "quantity": "10",
                },
            )
            assert response.status_code == 200
            ids.append(response.json()["id"])
        return ids

    @pytest.mark.parametrize(
        "params, newest_first",
        [
            ({"sort_by": "placed_at", "sort_order": "desc"}, True),
            ({"sort_by": "placed_at", "sort_order": "asc"}, False),
            # The order defaults to ascending
            ({"sort_by": "placed_at"}, False),
        ],
    )
    def test_get_orders_sorted(
        self,
        client: TestClient,
        params: dict,
        newest_first: bool,
    ):
        # setup
        placed = self._place_buys(client, 3)

        # test
        response = client.get(self.url, params=params)

        # validation
        assert response.status_code == 200
        expected = placed[::-1] if newest_first else placed
        assert [order["id"] for order in response.json()] == expected

    def test_get_orders_between_placing_times(self, client: TestClient):
        # setup
        self._place_buys(client, 3)
        placed = client.get(self.url, params={"sort_by": "placed_at"}).json()
        first, second, third = (order["placed_at"] for order in placed)

        # test
        response = client.get(
            self.url,
            # The lower bound is inclusive and the upper one exclusive
            params={"placed_at_or_after": second, "placed_before": third},
        )

        # validation
        assert response.status_code == 200
        assert [order["placed_at"] for order in response.json()] == [second]
        assert first < second < third

    def test_get_orders_pages(self, client: TestClient):
        # setup
        placed = self._place_buys(client, 3)
        params = {"sort_by": "placed_at", "limit": 2}

        # test
        first = client.get(self.url, params={**params, "page": 1}).json()
        second = client.get(self.url, params={**params, "page": 2}).json()

        # validation
        assert [order["id"] for order in first + second] == placed

    @pytest.mark.parametrize(
        "params",
        [
            {"sort_by": "price"},  # not a sort option of orders
            {"sort_order": "sideways"},
            {"sortby": "placed_at"},  # a typo is refused, not ignored
            {"limit": 0},
            {"limit": 101},
            {"page": 0},
            {
                "placed_at_or_after": "2025-03-02T00:00:00Z",
                "placed_before": "2025-03-01T00:00:00Z",
            },
        ],
    )
    def test_get_orders_refuses_a_bad_query(self, client: TestClient, params: dict):
        # test
        response = client.get(self.url, params=params)

        # validation
        assert response.status_code == 422


class TestContractsController:
    def setup_method(self):
        self.url = "/v1/supported-contracts"

    async def test_get_supported_contracts_one_element(
        self,
        client: TestClient,
        supported_contract_gb,
    ):
        response = client.get(
            url=self.url,
        )

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["contract_id"] == UK_BL_MAR_25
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
        client: TestClient,
    ):
        response = client.get(
            url=self.url,
        )

        assert response.status_code == 200
        assert len(response.json()) == 0

    async def test_get_supported_contracts_refuses_an_unknown_parameter(
        self,
        client: TestClient,
    ):
        # test: contracts take no filters
        response = client.get(self.url, params={"contract_id": UK_BL_MAR_25})

        # validation
        assert response.status_code == 422


class TestOrderValidation:
    def setup_method(self):
        self.url = "/v1/orders"

    def _order_payload(self, **overrides) -> dict:
        payload = {
            "contract_id": UK_BL_MAR_25,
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
            {"type": OrderType.MARKET},  # with the payload's price
            {"type": OrderType.MARKET, "price": None},
            {"quantityy": "10"},  # a misspelled field is refused, not ignored
        ],
    )
    def test_invalid_order_is_rejected(
        self,
        client: TestClient,
        overrides: dict,
    ):
        # setup
        payload = self._order_payload(**overrides)

        # test
        response = client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422

    @pytest.mark.usefixtures("supported_contract_gb")
    @pytest.mark.parametrize(
        "overrides",
        [
            {"quantity": "1000"},
            {"price": "1000"},
        ],
    )
    def test_an_order_the_journal_cannot_store_is_rejected_and_trading_goes_on(
        self,
        client: TestClient,
        overrides: dict,
    ):
        # Test
        response = client.post(self.url, json=self._order_payload(**overrides))
        after = client.post(self.url, json=self._order_payload())

        # Validation: rejected before matching, so the contract was never halted
        assert response.status_code == 422
        assert after.status_code == 200

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_unknown_contract_is_rejected(
        self,
        client: TestClient,
    ):
        # setup
        payload = self._order_payload(contract_id="NOPE")

        # test
        response = client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422
        assert "NOPE" in response.json()["detail"]

    def test_contract_missing_from_db_is_rejected(
        self,
        client: TestClient,
    ):
        # setup
        payload = self._order_payload()

        # test
        response = client.post(self.url, json=payload)

        # validation
        assert response.status_code == 422

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_order_does_not_query_contracts(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        # setup
        def fail(*args, **kwargs):
            raise AssertionError("contracts must come from the startup registry")

        monkeypatch.setattr(ContractReader, "get_by", fail)
        monkeypatch.setattr(ContractReader, "get_many", fail)

        # test
        response = client.post(self.url, json=self._order_payload())

        # validation
        assert response.status_code == 200

    @pytest.mark.usefixtures("supported_contract_gb")
    def test_unknown_contract_does_not_query_contracts(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ):
        # setup
        def fail(*args, **kwargs):
            raise AssertionError("contracts must come from the startup registry")

        monkeypatch.setattr(ContractReader, "get_by", fail)
        monkeypatch.setattr(ContractReader, "get_many", fail)

        # test
        response = client.post(self.url, json=self._order_payload(contract_id="NOPE"))

        # validation
        assert response.status_code == 422


@pytest.mark.usefixtures("supported_contract_gb")
class TestOrderLifecycle:
    def _place(self, client, side, price="100.00", quantity="10", trader=None):
        response = client.post(
            "/v1/orders",
            json={
                "contract_id": UK_BL_MAR_25,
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

    def test_get_order(self, client: TestClient):
        # setup
        placed = self._place(client, OrderSide.BUY)

        # test
        response = client.get(_order_url(placed))

        # validation
        assert response.status_code == 200
        assert response.json()["id"] == placed["id"]

    def test_get_unknown_order(self, client: TestClient):
        # test
        response = client.get(f"/v1/contracts/{UK_BL_MAR_25}/orders/{uuid4()}")

        # validation
        assert response.status_code == 404

    # DELETE /orders/{order_id}

    def test_cancel_order(self, client: TestClient):
        # setup
        placed = self._place(client, OrderSide.BUY)

        # test
        response = client.delete(_order_url(placed))

        # validation
        assert response.status_code == 200
        assert response.json()["status"] == ProcessedOrderStatus.CANCELLED
        assert response.json()["cancel_reason"] == "user"
        stored = client.get(_order_url(placed)).json()
        assert stored["cancel_reason"] == "user"

    def test_cancelled_order_is_not_matched(self, client: TestClient):
        # setup
        placed = self._place(client, OrderSide.BUY)
        client.delete(_order_url(placed))

        # test
        sell = self._place(
            client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # validation
        assert sell["trades"] == []
        assert sell["status"] == OpenOrderStatus.OPEN

    def test_cancel_unknown_order(self, client: TestClient):
        # test
        response = client.delete(f"/v1/contracts/{UK_BL_MAR_25}/orders/{uuid4()}")

        # validation
        assert response.status_code == 404

    def test_an_order_is_not_found_under_another_contract(self, client: TestClient):
        # setup
        placed = self._place(client, OrderSide.BUY)
        elsewhere = {**placed, "contract_id": DE_BL_MAR_25}

        # test
        got = client.get(_order_url(elsewhere))
        cancelled = client.delete(_order_url(elsewhere))
        trades = client.get("/v1/trades", params=_order_key(elsewhere))

        # validation: the order rests untouched in its own contract
        assert (got.status_code, cancelled.status_code, trades.status_code) == (
            404,
            404,
            404,
        )
        assert client.get(_order_url(placed)).json()["status"] == OpenOrderStatus.OPEN

    def test_cancel_under_an_unknown_contract(self, client: TestClient):
        # setup
        placed = self._place(client, OrderSide.BUY)

        # test
        response = client.delete(_order_url({**placed, "contract_id": "NO-SUCH"}))

        # validation
        assert response.status_code == 404

    def test_cancel_filled_order_is_rejected(self, client: TestClient):
        # setup
        buy = self._place(client, OrderSide.BUY)
        self._place(
            client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # test
        response = client.delete(_order_url(buy))

        # validation
        assert response.status_code == 409
        assert response.json()["detail"] == (
            f"Order {buy['id']} is filled and cannot be cancelled"
        )
        assert client.get("/v1/trades", params=_order_key(buy)).json()

    # GET /trades

    def test_get_trades_by_order(self, client: TestClient):
        # setup
        buy = self._place(client, OrderSide.BUY)
        sell = self._place(
            client,
            OrderSide.SELL,
            trader="fe4f4479-6740-4103-9fb4-13f562b52b85",
        )

        # test
        response = client.get("/v1/trades", params=_order_key(sell))

        # validation
        assert response.status_code == 200
        trades = response.json()
        assert len(trades) == 1
        assert trades[0]["buy_order_id"] == buy["id"]
        assert trades[0]["sell_order_id"] == sell["id"]
        assert Decimal(trades[0]["quantity"]) == Decimal(10)

    # Self-trade prevention and failure handling, through the dispatcher

    def test_an_order_reaching_the_traders_own_order_is_cancelled(
        self,
        client: TestClient,
    ):
        # setup
        own = self._place(client, OrderSide.SELL)

        # test
        incoming = self._place(client, OrderSide.BUY)

        # validation
        assert incoming["status"] == ProcessedOrderStatus.CANCELLED
        assert incoming["trades"] == []
        assert incoming["cancel_reason"] == "self_trade"
        stored = client.get(_order_url(incoming)).json()
        assert stored["cancel_reason"] == "self_trade"
        resting = client.get(_order_url(own)).json()
        assert resting["status"] == OpenOrderStatus.OPEN
        assert resting["cancel_reason"] is None

    def test_a_halted_contract_refuses_writes_with_a_503(self, client: TestClient):
        # setup: the next persist fails, as a database outage would make it
        async def failing_persist(_):
            raise ConnectionError("database is down")

        client.app.state.exchange.dispatcher.persist = failing_persist  # type: ignore[attr-defined]
        with pytest.raises(ConnectionError):
            self._place(client, OrderSide.BUY)

        # test
        response = client.post(
            "/v1/orders",
            json={
                "contract_id": UK_BL_MAR_25,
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
    def _post(self, client: TestClient, contract: ContractId, side, price, quantity):
        return client.post(
            "/v1/orders",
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
        self,
        client: TestClient,
    ):
        # setup
        sell = self._post(
            client,
            UK_BL_MAR_25,
            OrderSide.SELL,
            "100.00",
            "5",
        )

        # test
        buy = self._post(
            client,
            DE_BL_MAR_25,
            OrderSide.BUY,
            "100.00",
            "5",
        )

        # validation
        assert buy.status_code == 200
        assert buy.json()["trades"] == []
        assert buy.json()["status"] == OpenOrderStatus.OPEN
        resting = client.get(
            "/v1/orders",
            params={"contract_id": UK_BL_MAR_25},
        ).json()
        assert [o["id"] for o in resting] == [sell.json()["id"]]

    def test_each_contract_enforces_its_own_tick_and_size(self, client: TestClient):
        # test: 100.01 is a tick for the UK contracts only, 3 is a lot for the March ones
        statuses = {
            "tick on UK": self._post(
                client,
                UK_BL_MAR_25,
                OrderSide.BUY,
                "100.01",
                "5",
            ).status_code,
            "tick on DE": self._post(
                client,
                DE_BL_MAR_25,
                OrderSide.BUY,
                "100.01",
                "5",
            ).status_code,
            "size on Q2": self._post(
                client,
                UK_BL_Q2_25,
                OrderSide.BUY,
                "100.05",
                "3",
            ).status_code,
            "size on DE": self._post(
                client,
                DE_BL_MAR_25,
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
