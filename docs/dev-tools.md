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

### Running the stack

`docker compose up --build` starts Postgres, runs the `migrate` service, then starts the API on port `8000`.
`migrate` is a one-shot container that runs `python -m ctenex.init_db`: it creates the schema and seeds the reference data (the `GB` country and the supported contracts).
It only creates what is missing and never updates or deletes existing rows, so it is safe on every `up` and your data survives restarts.
The `app` service starts only after `migrate` has completed successfully.

To wipe the dev database and start from scratch (this destroys all data):

```
just reset-db
```

This runs `init_db --reset`, which drops every table before recreating and reseeding them.
The `migrate` service cannot change existing tables, so schema changes need a reset until versioned migrations (for example Alembic) are introduced.
