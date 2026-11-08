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

# Mutation checks (see docs/dev-tools.md): `just mutate ctenex/domain/engine/recovery.py`,
# or a directory; ctenex/domain and the API's order rules by default. Needs the test
# database up. Fails if a mutant in the given paths is neither killed nor timed out.
# Always starts clean, because mutmut only rechecks mutants whose function changed (a
# test added or removed since is ignored), and runs one mutant at a time, because
# parallel runs share the test database and fail tests that the mutant did not break.
mutate *paths="ctenex/domain ctenex/api/v1/validation.py":
    #!/usr/bin/env bash
    set -euo pipefail
    # ctenex/domain/engine/recovery.py -> ctenex.domain.engine.recovery.*
    names=()
    for path in {{ paths }}; do
        module=${path%.py}
        module=${module%/}
        names+=("${module//\//.}.*")
    done
    rm -rf mutants
    uv run mutmut run --max-children 1 "${names[@]}"
    # Mutants outside the given paths are never run, so they stay "not checked". A
    # mutant that times out made the tests hang, which no correct code does: caught.
    left=$(uv run mutmut results | grep -v -e ': not checked$' -e ': timeout$' || true)
    if [ -n "$left" ]; then
        echo "Mutants not killed (inspect with: uv run mutmut show <name>):"
        echo "$left"
        exit 1
    fi
    echo "Every mutant was killed"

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
