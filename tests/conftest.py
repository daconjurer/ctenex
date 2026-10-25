# Shared fixtures are registered once here, so test modules use them by name
# instead of importing them (which linters read as unused imports / redefinitions).
pytest_plugins = ["tests.fixtures.db", "tests.fixtures.domain"]
