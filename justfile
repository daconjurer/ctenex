dirs := "ctenex/ tests/ drill/"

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

# Run all checks
check: lint format type-check test coverage coverage-html
