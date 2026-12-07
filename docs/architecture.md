Architecture
============

The exchange is one FastAPI app.
The order books live in memory, where orders are matched, and every match cycle is journaled to Postgres before the response is sent: the command, and the orders and trades it changed.
Postgres is the source of truth across restarts: at startup the app rebuilds its books from the live orders stored there.

Components
----------

```mermaid
flowchart LR
    clients["HTTP clients<br/>(curl, scripts)"]

    subgraph app["API app (one process)"]
        controllers["Controllers<br/>/v1/... and /status"]
        service["ExchangeService"]
        dispatcher["Dispatcher<br/>one lock per contract"]
        engine["MatchingEngine<br/>one order book per contract"]
        writer["PostgresPersistence<br/>(writer)"]
        readers["Readers<br/>orders, trades, contracts"]
    end

    db[("Postgres<br/>commands, orders, trades, contracts")]

    clients -->|HTTP| controllers
    controllers --> service
    service -->|"place, cancel"| dispatcher
    dispatcher -->|match| engine
    dispatcher -->|"journal the cycle"| writer
    writer --> db
    service -->|"list, get"| readers
    readers --> db
```

- **Writes** (placing and cancelling an order) go through the dispatcher, which matches in memory and then journals the command with its result.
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
    L->>DB: open a connection per registered contract<br/>and take its advisory lock on it
    Note over L,DB: a second app fails here instead of diverging
    L->>D: build the engine, the writer and the dispatcher
    L->>DB: stream the open and partially filled orders,<br/>ordered by placed_at
    loop each live order
        L->>E: add it to its book (no matching)
    end
    L->>DB: each contract's highest journaled sequence and latest time
    L->>D: continue each contract's sequence and time after them
    L->>L: refuse to start if a book is crossed
    Note over L: serve requests
```

The registry decides which contracts the app serves: it builds one book, one dispatcher lock and one ownership lock per registered contract.
The ownership lock means only one process ever writes a contract, so its in-memory book and Postgres cannot be changed from two places.
Each contract's lock lives on its own Postgres session, and that session also carries every journal write for the contract, so a write can only commit while the lock is held.
If the session ends (a killed backend, a database restart, a broken connection), the lock is released and another process could take the contract, but every later write on the dead session fails, so a stale owner can never land a commit beside the new one.
The app also notices at once when a session ends and refuses that contract's writes with a `503` until it is restarted; the other contracts keep serving.
A network stall ends nothing: the writes wait, and the contract carries on once the network recovers.
These connections come from their own engine, outside the request pool, since each is held for as long as the app serves.
The rebuild loads orders in their stored time order, so resting orders keep their remaining quantity and time priority across a restart.
It also continues each contract's sequence and time after the end of its command journal, so no id is ever given twice, even after a cancel, which leaves no order, and new orders queue behind the rebuilt ones whatever the wall clock says.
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
    D->>D: number the cycle and stamp placed_at,<br/>both strictly increasing per contract
    D->>E: place_order(command, sequence, placed_at)
    E-->>D: the order, its trades and the resting orders it changed
    D->>W: save(cycle, result)
    W->>DB: the command, the orders and the trades<br/>in one transaction, on the session<br/>holding the contract's lock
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
- Cancelling follows the same path: the order is removed from the book, and the cancel and the order's new status are saved under the same lock.

Ids
---

A **cycle** is one command's turn on its contract: the dispatcher takes the contract's lock, the engine carries out the command, the outcome is journaled, and the lock is released.
Every order and every cancel the engine carries out has exactly one cycle; a cancel's cycle matches nothing.

Each contract numbers its cycles: every cycle takes the contract's next **sequence** number, from 1, under the contract's lock.
The number is a logical clock: it orders the contract's commands with no ties, which `placed_at` only approximates, and it moves once per cycle, never with time.
Every cycle also takes a time under the lock, strictly increasing per contract, and a place cycle's time is its order's `placed_at`.
A trade's **fill** is its position within the cycle that made it, from 1.

| Numbering | Gaps? | Why |
|---|---|---|
| Cycles (sequence) | none | every cycle takes the next number |
| Orders | yes | an order takes the number of the cycle that placed it, and a cancel's cycle takes a number without placing an order |
| Fills within a cycle | none | 1, 2, 3 and so on |

A cycle whose journal write fails stores nothing, and its number is given again after the rebuild, so what Postgres holds has no gaps in the cycles.
A refused command (a halted contract's `503`, a validation `422`, a cancel of an order that is not resting) changes nothing, takes no number and is not journaled.

- An order's id is the sequence number of the cycle that placed it, so an order is named by `(contract_id, id)`, and a contract's order ids skip the numbers its cancels took.
- A trade is named by `(contract_id, sequence, fill)`: the cycle that made it (in continuous trading, the incoming order's id) and its position in that cycle, from 1.
- The engine takes the sequence number and `placed_at` from the dispatcher, and every trade of a cycle carries the cycle's `placed_at`, so the same book and the same inputs always give the same trades.
  The engine itself reads no clock and draws no id, and an architecture test holds it to that.

These keys are unique across the exchange only because a contract id is never reused, not even for a contract that was deleted: a contract id names one instrument for good.

The command journal
-------------------

`book.commands` holds every accepted command, one row per cycle, named by `(contract_id, sequence)` and with the cycle's time and the version of the matching rules that applied it.
It is not a log of every inbound command: a refused command takes no number and leaves no row, so a replay never sees it.
A place command's row has its order's fields and type, and a cancel's the order it cancelled; CHECK constraints keep each kind to its own fields.
The writer stores the command in the cycle's transaction, with the orders and trades it changed, so a failed cycle rolls back its command with its outcome, and the journal holds exactly the commands the engine applied.
Each stored order references its place command, by a foreign key from `(contract_id, id)` to `(contract_id, sequence)`, so no order is stored without its command and the journal reaches past every stored order.
Rows are kept for good for now (archiving is VS-297's question).

The journal is the home of each contract's sequence: a rebuild continues each contract after its highest journaled sequence and its latest journaled time.
The restore is exact because a cycle commits in one transaction on the session holding the contract's lock, so only failed cycles, answered with an error, used higher numbers.
So a contract's journal runs from 1 to its highest sequence with no gaps, and a skipped number is a lost command: the startup logs each contract whose journal skips sequences (`CommandReader.gaps`), as an error, and still continues the contract after its highest sequence, so no id is reused.

The orders and trades are the journal's outcomes, and the commands are its inputs, so the journal can also be checked by replay: `ctenex/domain/engine/replay.py` feeds a contract's commands, in sequence and with their journaled sequence and time, through a fresh engine.
Matching is deterministic, so the replay makes the same trades and leaves the same book, or the journal is incomplete.
`tests/ctenex/scenarios/test_scenarios_persisted.py` runs that check on every golden scenario: it runs the scenario through the dispatcher and Postgres, replays the stored commands, and compares the trades and the books.

A replay is exact only on the matching rules that applied the commands, so each row carries `MatchingEngine.VERSION`, and `replay` refuses a cycle stamped with another version rather than show what the current rules make of it.
Bump `MatchingEngine.VERSION` with any change that can make the same commands match differently (a new order type alone does not, a changed priority rule does).
Restarts do not depend on it: a rebuild loads the stored resting orders, not a replay, so a new version never stops the exchange from starting on an older journal.
