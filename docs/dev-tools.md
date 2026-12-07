## Dev tools

You can run the linting, formatting, tests and static analysis with `just`:

```
just lint
just format
just type-check
just test
just coverage
```

> Note: `just check` runs everything; `just static` runs just the read-only
> checks (lint, format, type-check) that CI and the no-mistakes gate use.

Multi-line argument lists, collections and signatures end with a trailing comma, so the formatter keeps them one item per line.
The formatter cannot add that comma itself, so `just lint` adds it (ruff rule `COM812`) and CI fails without it; run `just lint` before `just format`.
The rule is set in `pyproject.toml`, so editors running ruff flag a missing comma too; `ruff format` prints a warning that `COM812` may conflict with it, which is expected (the two were checked to agree).

### DB-backed tests

The matching engine and order book tests run against a real Postgres. Start a
throwaway instance (isolated from the dev database - separate container, host
port `5433`, in-memory storage) before running the suite:

```
just test-db-up     # docker compose -f docker-compose.test.yaml up -d --wait
just test
just test-db-down   # tear it down
```

> Note: `just test-db` runs the whole sequence (start, test, coverage,
> teardown), tearing the database down even if the tests fail.

Connection settings are set directly in `conftest.py`, isolated to the test
run - no env file involved. Each test creates and drops the schema, so no
seeding step is needed.

### Matching scenarios

`tests/ctenex/scenarios/files/*.yaml` are declarative matching scenarios.
Each file is run against a fresh in-memory engine by `tests/ctenex/scenarios/test_scenarios.py`, so a new file is picked up by `just test` with no code change.
The runner itself lives in `tests/fixtures/scenario_runner.py` and is tested in `tests/ctenex/scenarios/test_runner.py`.

```yaml
name: partial fill across two price levels
steps:
  - place: {id: s1, trader: alice, side: sell, type: limit, price: "100", quantity: "5"}
  - place: {id: b1, trader: bob, side: buy, type: limit, price: "100", quantity: "8"}
    expect:
      status: partially_filled
      trades:
        - {buy: b1, sell: s1, price: "100", quantity: "5"}
  - cancel: b1
    expect: {status: cancelled}
expect_book: {bids: [], asks: []}
```

- A step is either `place` or `cancel` (by order id).
  Orders and traders are names; the runner maps them to stable UUIDs and gives each step an increasing `placed_at`, so time priority follows step order.
- A `place` step can name its `contract` (default `UK-BL-MAR-25`).
  `expect_book` describes the default contract's book, so a scenario with orders on other contracts checks those through the `status` and `trades` of their steps.
- `expect` on a step is optional and checks only the keys you give (`status` of the order after the step, its `cancel_reason`, and the `trades` it produced, in order).
- `expect_book` is optional and lists the resting orders per side, best price first and in time order within a price.
- Write prices and quantities as quoted strings so they stay exact decimals.
- A malformed file (unknown field, unknown order, duplicate id, a step with both or neither action) raises `ScenarioError` naming the file and step.
- `description` is optional text under `name` that states the hypothesis the scenario checks.
  Avoid a colon followed by a space in it, or quote the text, since YAML reads that as a nested mapping.
- A mismatch fails the test with a diff of the expected and actual outcome.

Each run is narrated: the scenario and its description, then every step (the order placed or cancelled, the resulting status, the trades, each expectation checked, and the book afterwards).
The narration shows automatically when a scenario fails.
To see it for a passing scenario, run one with `-s`:

```
uv run pytest "tests/ctenex/scenarios/test_scenarios.py::test_scenario[exact_fill]" -s
```

### Property tests

`tests/ctenex/domain/engine/test_matching_properties.py` runs the in-memory engine through random sequences of limit orders, market orders and cancels (Hypothesis stateful testing).
After every step it checks the book invariants: every order keeps the order rules of `ctenex/domain/rules/orders.py`, traded quantity is conserved, only live limit orders rest, orders rest in arrival order within a price, and the book is never crossed.
Each placement also checks its remainder (a cancelled order never rests, and a limit order is cancelled only by reaching its own trader's order) and its trades: no self-trades, every limit price is respected, trades execute at the resting price, and the book is walked best price first and oldest first.
A failure is shrunk to a minimal sequence and printed as a reproduction.
It runs with the rest of the suite and needs no database.
The default Hypothesis profile (200 sequences of up to 40 steps) takes about two seconds.
`just test-deep` runs the `deep` profile (5000 sequences of up to 80 steps, with the example database off) for a long soak, for example before a risky engine change.
The profiles are registered in `tests/conftest.py` and chosen with `HYPOTHESIS_PROFILE`.

### Mutation checks

A mutation check makes a deliberate wrong change to the code (a mutant) and confirms that a test fails.
A passing suite only shows that the tests agree with the code; a mutant that survives shows a rule no test enforces, or dead code.
Run one after new logic on a correctness path (matching, persistence, recovery), before review.

`just mutate` runs [mutmut](https://github.com/boxed/mutmut) against the whole suite, so it needs the test database up (`just test-db-up`).
Give it the files or directories a change touches; with no argument it checks all of `ctenex/domain`, the order rules (`ctenex/domain/rules/`) included:

```
just mutate ctenex/domain/engine/recovery.py ctenex/domain/engine/dispatcher.py
```

mutmut generates the mutants (flipped comparisons, changed constants, removed arguments and so on) and runs each one against only the tests that cover the mutated function.
It works on a copy of the code under `mutants/` (gitignored), so it never changes your files or git state.
The configuration is `[tool.mutmut]` in `pyproject.toml`.

The recipe runs one mutant at a time and starts from scratch every time, which makes it slow (about a minute for `recovery.py`, four for `ownership.py`, and from 15 to 50 minutes for all of `ctenex/domain`), for two reasons:

- In parallel, the mutants share the test database and the machine, so tests fail for reasons the mutant did not cause (for example a lock held by another run), and the mutant counts as killed. A parallel run of `ctenex/domain` reported 1 survivor where a serial one reported 56.
- mutmut's incremental runs only recheck mutants whose function changed, so a test added or removed since keeps its stale result.

The recipe fails if any mutant in the given paths is not killed, and lists them.
A mutant that times out counts as caught: it made the tests hang, which no correct code does.
Loops that end only because each step makes progress, such as the matching engine's walk of the book, time out under a mutant that stops the progress, rather than fail an assertion.
Each such mutant waits out mutmut's timeout, so those runs take longer.
`uv run mutmut show <name>` prints a mutant's diff, and `uv run mutmut browse` explores them all.
A survivor means a missing test or dead code: add the test, or delete the code.
If the mutant cannot change behaviour (an equivalent mutant, or a log message), exclude it, with a comment saying why.
Log calls are already excluded, by `do_not_mutate_patterns` in `[tool.mutmut]`.
Put `# pragma: no mutate start` and `# pragma: no mutate end` on their own lines around it; every line in between is skipped:

```python
# Ids are unique, so `<` and `<=` cannot differ here.
# pragma: no mutate start
if last and (order.placed_at, order.id) < (last.placed_at, last.id):
    # pragma: no mutate end
    raise UnorderedRebuildError(order, last)
```

`start` and `end` only count between statements: inside brackets (a call's arguments, a chained query) mutmut ignores them.
There, end the line with `# pragma: no mutate` instead; the line is already split, so `ruff format` leaves it alone.
Elsewhere, avoid the trailing form: `ruff format` moves it to the closing bracket when it wraps the line, where it stops working.
A pragma'd line also takes out every mutant of the code around it that reaches that line, such as the enclosing call's dropped arguments or the assignment's `x = None`, which the tests would otherwise kill.
So keep pragmas few, and prefer code with no equivalent mutant at all, as `stream_live_orders` does by filtering `is_deleted.is_(False)` itself instead of passing `include_deleted=False`.
An unmatched `start` or `end` makes mutmut stop with an error.

A targeted check that mutmut cannot generate (for example, a global lock instead of a per-contract one) can still be done by hand.
Two pitfalls have given wrong results before:

- Restore the file from a backup copy, never with `git checkout`, which also reverts any uncommitted fix in the file.
- Run the tests with `PYTHONDONTWRITEBYTECODE=1`. Python reuses a cached `.pyc` when the source's size and modification time (in whole seconds) match, so a same-size mutation restored within the same second keeps running the mutant.

### Running the stack

`just up` (`docker compose up --build`; extra arguments such as `-d` are passed on) starts Postgres, runs the `migrate` service, then starts the API on port `8000`, with the exchange routes under `http://localhost:8000/v1/` and the interactive docs at the root.
The database credentials default to `ctenex` (user, password and database name); set `DB_USER`, `DB_PASS` or `DB_NAME` in the environment or a `.env` file to override them.
The app always journals to Postgres, so it needs the migrated database to start; there is no database-free mode.
`migrate` is a one-shot container that runs `python -m ctenex.init_db`: it applies the Alembic migrations (`alembic upgrade head`) and seeds the reference data (the `GB` country and the default contracts).
Migrations apply only once and the seed only inserts what is missing, so it is safe on every `up` and your data survives restarts.
The `app` service starts only after `migrate` has completed successfully.

If the app fails to start (for example on a restart while Postgres is unreachable), it exits, and its `restart: on-failure` policy retries with Docker's backoff (up to a minute between attempts) until it starts.
The container runs uvicorn without `--reload`, because the reloader outlives a failed startup and would leave the container up while serving nothing.
For hot reload, start the stack with `just up --watch`: compose syncs every change under `ctenex/` into the container and restarts the app, which rebuilds the books from Postgres.
Running the app outside compose (`uv run python -m ctenex.api.main`) keeps uvicorn's own reload in dev mode.

The `app` service has a healthcheck on `GET /status`, so `docker compose ps` shows it as `healthy` once the API answers, and `just up -d --wait` returns only then (after the books are rebuilt).
It is a liveness check: `/status` answers while the process serves, even if a contract is halted.
Plain compose only reports an `unhealthy` container (for example one whose event loop is stuck) and does not restart it; restart it by hand with `docker compose restart app`.

### Onboarding a contract

Contracts are data: the app serves whatever is in the contract registry (`metadata.contracts`), with one book, lock and ownership lock per contract.
To onboard one, add it to `build_contracts` in `ctenex/seed.py` and run `migrate`, then restart the app.
Inserting the row by hand also works, but `id`, `is_deleted` and `is_active` have no database default (the app sets them), and its country, unit and currency must already exist.
The app reads the registry at startup, so a new contract is accepted and traded only after the restart.

To wipe the dev database and start from scratch (this destroys all data):

```
just reset-db
```

This runs `init_db --reset`, which drops every table (and the migration history) before migrating and reseeding.
A database created before Alembic was introduced has no migration history, so it needs this reset once.

### Failure drill

The drill runs the stack with [Toxiproxy](https://github.com/Shopify/toxiproxy) between the app and Postgres, so network faults can be injected on cue under load.
It runs as its own compose project, `ctenex-drill`, so its data stays out of the dev database and it does not clash with the test database's project.
The containers keep their fixed names (`ctenex_db`), so stop the dev stack first.
The `drill-*` recipes in the justfile wrap the compose and `psql` commands:

```
just drill-up
uv run python drill/load.py seed 3000          # resting orders that never cross
uv run python drill/load.py run --seconds 30   # load; prints the outcomes per second
```

While `run` is going, inject a fault from another shell, for example:

```
# A stall: data is held, not lost (what a real network blip looks like to TCP)
curl -XPOST localhost:8474/proxies/postgres/toxics \
  -d '{"name":"stall","type":"latency","stream":"downstream","attributes":{"latency":10000}}'
curl -XDELETE localhost:8474/proxies/postgres/toxics/stall

# Connections reset
curl -XPOST localhost:8474/proxies/postgres/toxics \
  -d '{"name":"reset","type":"reset_peer","stream":"upstream","attributes":{"timeout":0}}'
curl -XDELETE localhost:8474/proxies/postgres/toxics/reset

# Postgres restarts or freezes
docker restart ctenex_db
docker pause ctenex_db && sleep 3 && docker unpause ctenex_db
```

Toxiproxy's `timeout` toxic drops the bytes sent while it is on, which breaks every connection that sent any, so it behaves as a reset rather than a stall.
After a fault, `drill/check.sql` lists every order whose stored state disagrees with its trades (no rows means the journal is consistent):

```
just drill-check
```

`drill/big_book.sql` inserts resting orders in bulk, each with its place command, to time a restart's rebuild with a big book:

```
just drill-big-book 1000000
```

To stop the drill (`v=1` drops its data too):

```
just drill-down
```

### Changing the schema

Schema changes are Alembic migrations in `alembic/versions/`, applied with `alembic upgrade head`.
After changing a table in `ctenex/domain/persistence/tables.py`, generate the migration against a database at the previous head, then review it:

```
uv run alembic revision --autogenerate -m "describe the change"
```

`tests/ctenex/test_migrations.py` fails when the migrations and the models disagree, and checks that the schema can be downgraded to empty and migrated again.

### Where code lives

- `ctenex/domain/engine/` is the matching engine: models, the price-level book, the dispatcher, the startup rebuild of the books (`recovery.py`) and the replay of the command journal (`replay.py`).
  It is pure and in memory, and never imports SQLAlchemy, the API or `persistence/`.
- `ctenex/domain/persistence/` is everything that talks to Postgres: the tables (`CommandRow`, `OrderRow`, `TradeRow`, `ContractRow`), the writer, the readers and contract ownership.
- `ctenex/api/v1/` holds the request and response schemas, the service the controllers call, and the controllers.
- "Order book" means the price-level book in `engine/order_book/`, and nothing else.

`tests/ctenex/test_architecture.py` enforces the first rule, and that only `persistence/`, the migration service (`init_db.py`, `seed.py`) and Alembic import the table classes.
