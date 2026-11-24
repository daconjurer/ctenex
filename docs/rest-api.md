REST API
========

The exchange routes are served under `/v1/`, for example `http://localhost:8000/v1/orders`.
`GET /status` (unversioned) reports that the app is up, and the interactive API docs are served at the root, `http://localhost:8000/`.

Orders are matched in memory, and every order and trade is also stored in Postgres, which the list and lookup routes read.
An order is stored before the response is sent.
At startup the app rebuilds its books from the open and partially filled orders in Postgres, so resting orders keep their remaining quantity and time priority across restarts.
Enum values are lowercase strings: `buy` or `sell` for the side, `limit` or `market` for the type.

Contracts
---------

The exchange serves the contracts in its registry (the `metadata.contracts` table), each with its own book, so an order only ever trades against orders on the same contract.
The default seed onboards these three:

| Contract | Delivery | Tick size | Contract size | Quantity unit | Currency |
| --- | --- | --- | --- | --- | --- |
| `UK-BL-MAR-25` | monthly, March 2025, GB | 0.01 | 1 | MW | GBP |
| `DE-BL-MAR-25` | monthly, March 2025, DE | 0.05 | 1 | MW | EUR |
| `UK-BL-Q2-25` | quarterly, April to June 2025, GB | 0.01 | 5 | MW | GBP |

The contract size is the lot: quantities are whole multiples of it, in the contract's quantity unit.
Prices are in the contract's currency, per MWh for power.
`GET /v1/supported-contracts` returns the unit and the currency of each contract.

Endpoints
---------

Paths are relative to `/v1/`.

| Method | Path | Description |
|---|---|---|
| `POST` | `/orders` | Place an order. Returns the order and any trades it produced. |
| `GET` | `/orders` | List orders. |
| `GET` | `/contracts/{contract_id}/orders/{order_id}` | Get one order. |
| `DELETE` | `/contracts/{contract_id}/orders/{order_id}` | Cancel an order. |
| `GET` | `/trades?contract_id=...&order_id=...` | List the trades of an order. |
| `GET` | `/supported-contracts` | List the contracts. |

### Placing an order

```
curl -X POST http://localhost:8000/v1/orders \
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
A cancelled order carries a `cancel_reason` (`null` for every other order): `user` for a cancel through `DELETE`, `self_trade` for the self-match above and `market_remainder` for what a market order could not fill.
If saving to Postgres fails, writes to that contract are refused with a `503` until the app is restarted, because the book and the database no longer agree.
If the app loses its hold on a contract (that contract's ownership session in Postgres ends, as in a database restart or a broken connection), writes to that contract are refused with a `503` until it is restarted, because another process may be serving it.
While Postgres is unreachable but the connection survives (a network stall), requests wait and are answered once it recovers, so set your client's timeout with that in mind.
A request that times out on your side may still be placed once the exchange recovers, so before resending an order, look for it with `GET /v1/orders?trader_id=...`.
The restart rebuilds the book from Postgres.

### Listing orders

`GET /orders` accepts these optional query parameters: `contract_id`, `trader_id`, `side`, `type`, `status`, `price`, `quantity`, `placed_at_or_after`, `placed_before`, `sort_by`, `sort_order`, `limit` and `page`.
`placed_at_or_after` and `placed_before` bound the placing time, the first inclusive and the second exclusive, and `placed_before` must be later than `placed_at_or_after`.
`sort_by` takes `placed_at`, and `sort_order` takes `asc` (the default) or `desc`; without `sort_by` the orders are not sorted.
`GET /supported-contracts` accepts `limit` and `page`.
`limit` is the page size, from 1 to 100 (default 10), and `page` counts from 1 (the default).
Both list endpoints answer `422` to a query parameter they do not accept, so a misspelled one is refused instead of ignored.

### Getting an order

An order is named by its contract and its id, since an order id is unique only within its contract.
The id is a number: the exchange numbers each contract's orders and cancels in the order it handles them, from 1, so a contract's order ids increase with time and skip the numbers its cancels took.
`GET /contracts/{contract_id}/orders/{order_id}` returns the order, or `404` if that contract has no such order.

### Cancelling an order

`DELETE /contracts/{contract_id}/orders/{order_id}` cancels the order and returns it with the status `cancelled`.
A cancelled order is no longer matched.

| Status | When |
|---|---|
| `200` | The order was open or partially filled and is now cancelled. |
| `404` | That contract has no such order. |
| `409` | The order is already filled or cancelled. |

### Listing the trades of an order

`GET /trades?contract_id=<contract>&order_id=<id>` returns the trades in which the order took part, as buyer or as seller.
It answers `404` if that contract has no such order.

Order validation
----------------

`POST /orders` rejects an invalid order with `422` and every rule it breaks in `detail`, separated by `; ` and in the order below, for example `{"detail": "Quantity must be a multiple of the contract size (1); Price must be a multiple of the tick size (0.01)"}`.
An order for a contract that does not exist is rejected before any rule runs, with `Unknown contract: <id>` alone.

1. The contract exists.
2. The quantity is positive.
3. The quantity is at most 999.99.
4. The quantity is a multiple of the contract's size.
5. The price is at most 999.99.
6. The price is positive.
7. The price is a multiple of the contract's tick size.

999.99 is the largest amount the journal stores (prices and quantities have 5 digits, 2 of them decimals), so a larger one is rejected rather than matched.
Rules 5 to 7 apply to limit orders only, since a market order has no price.
The shape of the order is checked before these rules, also with `422` and the problem in `detail`: a limit order must carry a `price` and a market order must not.
A field the order does not have, such as a misspelled one, is refused the same way rather than ignored.
Query parameters and enum values that are malformed (for example an unknown `side`) are rejected by the API with `422` as well.
