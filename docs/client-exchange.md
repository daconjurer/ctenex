Exchange client
================

To place an order, do:

```
python3 ctenex/exchange_client/cli.py UK-BL-MAR-25 buy limit 5 100.0
```

The arguments are the contract, the side, the order type, the quantity and the price.
The quantity must be a multiple of the contract size and the price a multiple of the tick size, see [Order validation](#order-validation).

The exchange lists three contracts, each with its own book, so an order only ever trades against orders on the same contract:

| Contract | Delivery | Tick size | Contract size | Quantity unit | Currency |
| --- | --- | --- | --- | --- | --- |
| `UK-BL-MAR-25` | monthly, March 2025, GB | 0.01 | 1 | MW | GBP |
| `DE-BL-MAR-25` | monthly, March 2025, DE | 0.05 | 1 | MW | EUR |
| `UK-BL-Q2-25` | quarterly, April to June 2025, GB | 0.01 | 5 | MW | GBP |

The contract size is the lot: quantities are whole multiples of it, in the contract's quantity unit.
Prices are in the contract's currency, per MWh for power.
`GET /supported-contracts` returns the unit and the currency of each contract.

To list all the orders, do:

```
python3 ctenex/exchange_client/cli.py list-orders
```

REST API
========

The API is served in two flavours with the same routes:

- `/v1/stateless/`: the same exchange, with every order and trade also stored in Postgres, which the list and lookup routes read.
  An order is stored before the response is sent.
  At startup it rebuilds its books from the open and partially filled orders in Postgres, so resting orders keep their remaining quantity and time priority across restarts.
- `/v1/stateful/`: an in-memory exchange, reset when the app restarts.

The interactive API docs are served at the root of each one.
Enum values are lowercase strings: `buy` or `sell` for the side, `limit` or `market` for the type.

Endpoints
---------

| Method | Path | Description |
|---|---|---|
| `POST` | `/orders` | Place an order. Returns the order and any trades it produced. |
| `GET` | `/orders` | List orders. |
| `GET` | `/orders/{order_id}` | Get one order. |
| `DELETE` | `/orders/{order_id}` | Cancel an order. |
| `GET` | `/trades?order_id=...` | List the trades of an order. |
| `GET` | `/supported-contracts` | List the contracts (stateless only). |

### Placing an order

```
curl -X POST http://localhost:8000/v1/stateless/orders \
  -H "Content-Type: application/json" \
  -d '{
    "contract_id": "UK-BL-MAR-25",
    "trader_id": "391d8651-5ef8-4d17-9a0c-43c96c29b213",
    "side": "buy",
    "type": "limit",
    "price": "100.00",
    "quantity": "10"
  }'
```

An order that matches is filled at the resting order's price.
A trader's order never matches their own resting orders.
An incoming order that reaches one of its own trader's resting orders is cancelled: fills it already made stand, the remainder is cancelled, and the resting order is untouched.
A market order never rests: whatever it could not fill is cancelled.
A cancelled order carries a `cancel_reason` (`null` for every other order): `user` for `DELETE /orders/{order_id}`, `self_trade` for the self-match above and `market_remainder` for what a market order could not fill.
On the stateless API, if saving to Postgres fails, writes to that contract are refused with a `503` until the app is restarted, because the book and the database no longer agree.
The restart rebuilds the book from Postgres.

### Listing orders

The stateless `GET /orders` accepts these optional query parameters: `contract_id`, `trader_id`, `side`, `type`, `status`, `price`, `quantity`, `placed_at_or_after`, `placed_before`, `sort_by`, `sort_order`, `limit` and `page`.
The stateful `GET /orders` requires `contract_id` and returns the orders resting in that contract's book.

### Getting an order

`GET /orders/{order_id}` returns the order, or `404` if it does not exist.

### Cancelling an order

`DELETE /orders/{order_id}` cancels the order and returns it with the status `cancelled`.
A cancelled order is no longer matched.

| Status | When |
|---|---|
| `200` | The order was open or partially filled and is now cancelled. |
| `404` | The order does not exist. On the stateful API this also covers filled orders, because only resting orders are kept. |
| `409` | Stateless only: the order is already filled or cancelled. |

### Listing the trades of an order

`GET /trades?order_id=<id>` returns the trades in which the order took part, as buyer or as seller.
The stateless API answers `404` if the order does not exist.
The stateful API returns an empty list for an order it has no trades for.

Order validation
----------------

`POST /orders` rejects an invalid order with `422` and a message in `detail`, for example `{"detail": "Quantity must be a multiple of the contract size (1)"}`.
The rules are checked in this order and the first failure is reported:

1. The contract exists.
2. The quantity is positive.
3. The quantity is a multiple of the contract's size.
4. Limit orders carry a price.
5. The price is positive.
6. The price is a multiple of the contract's tick size.

Market orders skip the price rules.
Query parameters and enum values that are malformed (for example an unknown `side`) are rejected by the API with `422` as well.
