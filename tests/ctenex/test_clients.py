import os
import subprocess
import sys

import pytest

# The clients talk to the exchange over HTTP, so they must load without the
# database settings that the root conftest sets for the rest of the suite
CLIENT_ENTRY_POINTS = (
    "ctenex.exchange_client.cli",
    "ctenex.bot.bots.basic.market_maker.bot",
    "ctenex.bot.bots.alpha.bot",
    "ctenex.bot.order_generation.cli",
)


@pytest.mark.parametrize("module", CLIENT_ENTRY_POINTS)
def test_a_client_loads_without_database_settings(module: str):
    # setup
    env = {k: v for k, v in os.environ.items() if not k.startswith("DB_")}

    # test: settings are read at import, so importing is where a client fails
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        env=env,
        capture_output=True,
        text=True,
    )

    # validation
    assert result.returncode == 0, result.stderr
