Architecture
============

The exchange is one FastAPI app.
The order books live in memory, where orders are matched, and every match cycle is journaled to Postgres before the response is sent.
Postgres is the source of truth across restarts: at startup the app rebuilds its books from the live orders stored there.

Components
----------

```mermaid
flowchart LR
    clients["Clients<br/>(CLI, bots, curl)"]

    subgraph app["API app (one process)"]
        controllers["Controllers<br/>/v1/... and /status"]
        service["ExchangeService"]
        dispatcher["Dispatcher<br/>one lock per contract"]
        engine["MatchingEngine<br/>one order book per contract"]
        writer["PostgresPersistence<br/>(writer)"]
        readers["Readers<br/>orders, trades, contracts"]
    end

    db[("Postgres<br/>orders, trades, contracts")]

    clients -->|HTTP| controllers
    controllers --> service
    service -->|"place, cancel"| dispatcher
    dispatcher -->|match| engine
    dispatcher -->|"journal the cycle"| writer
    writer --> db
    service -->|"list, get"| readers
    readers --> db
```

- **Writes** (placing and cancelling an order) go through the dispatcher, which matches in memory and then journals the result.
- **Reads** (listing and getting orders, trades and contracts) go straight to Postgres through the readers, never to the in-memory books.
- `ctenex/domain/engine/` (the dispatcher, the engine, the books and the rebuild) is pure and in memory: it never imports SQLAlchemy, the API or `persistence/`.
  Everything that talks to Postgres lives in `ctenex/domain/persistence/`.

Startup
-------

```mermaid
sequenceDiagram
    participant L as FastAPI Lifespan
    participant DB as Postgres
    participant D as Dispatcher
    participant E as MatchingEngine

    L->>DB: load the contract registry
    L->>DB: take an advisory lock per registered contract
    Note over L,DB: a second app fails here instead of diverging
    L->>D: build the engine, the writer and the dispatcher
    L->>DB: stream the open and partially filled orders,<br/>ordered by placed_at
    loop each live order
        L->>E: add it to its book (no matching)
        L->>D: continue time stamps after its placed_at
    end
    L->>L: refuse to start if a book is crossed
    Note over L: serve requests
```

The registry decides which contracts the app serves: it builds one book, one dispatcher lock and one ownership lock per registered contract.
The ownership lock means only one process ever writes a contract, so its in-memory book and Postgres cannot be changed from two places.
The locks live on one Postgres session, so if that session ends (a killed backend, a database restart) they are released and another process could take the contracts.
The app notices at once when the session ends, and through a ping every second when the connection goes silent (a network cut); from then on it refuses writes on every contract with a `503` until it is restarted.
The rebuild loads orders in their stored time order, so resting orders keep their remaining quantity and time priority across a restart.
If startup fails (a crossed book, a database error), the app releases the contract locks and closes its connections before exiting, as it does on a normal shutdown.

An order cycle
--------------

```mermaid
sequenceDiagram
    participant C as Client
    participant S as ExchangeService
    participant D as Dispatcher
    participant E as MatchingEngine
    participant W as PostgresPersistence
    participant DB as Postgres

    C->>S: POST /v1/orders
    S->>D: submit(order)
    activate D
    Note over D: take the contract's lock
    D->>D: stamp placed_at, strictly increasing per contract
    D->>E: add_order(order)
    E-->>D: the order, its trades and the resting orders it changed
    D->>W: save(result)
    W->>DB: one transaction
    alt saved
        W-->>D: ok
        D-->>S: result
        S-->>C: 200 with the order and its trades
    else the save failed
        W-->>D: error
        Note over D: halt the contract
        D-->>S: error
        S-->>C: 500, then 503 for the contract's writes until a restart
    end
    deactivate D
```

- The lock covers the match and the save, so the next order on that contract never matches against a book Postgres does not have yet.
  Contracts do not wait for each other.
- If a save fails, the engine has already changed the book and cannot undo it, so the contract is halted.
  A restart rebuilds the book from Postgres, which is the recovery.
- Cancelling follows the same path: the order is removed from the book and its new status saved under the same lock.
