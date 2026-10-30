import os

from hypothesis import settings

# Shared fixtures are registered once here, so test modules use them by name
# instead of importing them (which linters read as unused imports / redefinitions).
pytest_plugins = ["tests.fixtures.db", "tests.fixtures.domain"]

# Hypothesis profiles: `default` keeps the suite fast; `deep` is a long soak run
# (`just test-deep`). Select with HYPOTHESIS_PROFILE.
settings.register_profile(
    "default",
    max_examples=200,
    stateful_step_count=40,
    deadline=None,
)
settings.register_profile(
    "deep",
    max_examples=5000,
    stateful_step_count=80,
    deadline=None,
    database=None,
)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "default"))
