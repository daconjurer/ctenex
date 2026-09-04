DIRS = ctenex/ tests/

.PHONY: lint format type-check test coverage

# Default to --fix, can be overridden with make lint DIFF=1
DIFF_LINT_FLAG = $(if $(DIFF),--diff,--fix)
# Default to empty, can be overridden with make format DIFF=1
DIFF_FORMAT_FLAG = $(if $(DIFF),--diff,)

lint:
	uv run ruff check $(DIFF_LINT_FLAG) $(DIRS) && uv run ruff check --select I $(DIFF_LINT_FLAG) $(DIRS)

format:
	uv run ruff format $(DIFF_FORMAT_FLAG) $(DIRS)

type-check:
	uv run pyright $(DIRS)

test:
	uv run coverage run -m pytest tests --full-trace

coverage:
	uv run coverage report -m

coverage-html:
	uv run coverage html

# Convenience target to run all checks
check: lint format type-check test coverage coverage-html
