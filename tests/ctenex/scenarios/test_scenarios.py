from pathlib import Path

import pytest

from ctenex.domain.contracts import SEEDED_CONTRACTS
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from tests.fixtures.scenario_runner import run_scenario

SCENARIOS = sorted((Path(__file__).parent / "files").glob("*.yaml"))


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario(path: Path):
    # Setup
    engine = MatchingEngine()
    engine.start(SEEDED_CONTRACTS)

    # Test
    result = run_scenario(path, engine)

    # Validation
    print(f"\n{result.report}")  # shown on failure, and on a pass with `pytest -s`
    assert result.ok, f"\n{result.diff}"
