dirs := "ctenex/ tests/ drill/"

drill := "docker compose -p ctenex-drill -f docker-compose.yaml -f docker-compose.drill.yaml"
# psql in the dev database, with the credentials the container was started with
psql := "docker exec -i ctenex_db sh -c 'exec psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" \"$@\"' psql"

# Lint. Fixes in place by default; pass fix=false for CI mode (report and fail, change nothing).
lint fix="true":
    #!/usr/bin/env bash
    set -euo pipefail
    flag={{ if fix == "true" { "--fix" } else { "--no-fix" } }}
    uv run ruff check $flag {{ dirs }}
    uv run ruff check --select I $flag {{ dirs }}

# Format. Pass diff=1 to check without writing (CI mode).
format diff="":
    #!/usr/bin/env bash
    set -euo pipefail
    flag={{ if diff != "" { "--diff" } else { "" } }}
    uv run ruff format $flag {{ dirs }}

type-check:
    uv run basedpyright {{ dirs }}

# Static checks in CI mode (no autofix): lint, format, type-check.
static:
    just lint fix=false
    just format diff=1
    just type-check

test:
    uv run coverage run -m pytest tests --full-trace

# Long Hypothesis soak run of the property tests (no database needed).
test-deep:
    HYPOTHESIS_PROFILE=deep uv run pytest tests/ctenex/domain/engine/test_matching_properties.py

coverage:
    uv run coverage report -m

coverage-html:
    uv run coverage html

# The stack: Postgres, the migrations, then the API on port 8000. Extra args go to
# `docker compose up`, for example `just up -d`.
up *args:
    docker compose up --build {{ args }}

# Drop and recreate the dev database (destroys data). Needs the compose stack's `db` up.
reset-db:
    docker compose run --rm migrate python3 -m ctenex.init_db --reset

# Throwaway Postgres for the DB-backed test suite (see docker-compose.test.yaml).
test-db-up:
    docker compose -f docker-compose.test.yaml up -d --wait

test-db-down:
    docker compose -f docker-compose.test.yaml down -v

# Run the DB-backed test suite against a throwaway Postgres, start to finish.
test-db:
    #!/usr/bin/env bash
    set -euo pipefail
    just test-db-up
    trap 'just test-db-down' EXIT
    just test
    just coverage

# Failure drill: the stack with Toxiproxy in front of Postgres (see docs/dev-tools.md).
drill-up:
    {{ drill }} up --build -d

# Pass v=1 to drop the drill's data too.
drill-down v="":
    {{ drill }} down {{ if v != "" { "-v" } else { "" } }}

# Orders whose stored state disagrees with their trades; no rows means consistent.
drill-check:
    {{ psql }} < drill/check.sql

# Bulk-insert resting orders, to time a restart's rebuild with a big book.
drill-big-book count="1000000":
    {{ psql }} -v count={{ count }} < drill/big_book.sql

# Run all checks
check: lint format type-check test coverage coverage-html
