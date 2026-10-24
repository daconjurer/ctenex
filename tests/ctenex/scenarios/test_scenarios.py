from pathlib import Path

import pytest

from ctenex.domain.in_memory.matching_engine.model import MatchingEngine
from tests.ctenex.scenarios.runner import run_scenario

SCENARIOS = sorted(Path(__file__).parent.glob("*.yaml"))


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario(path: Path):
    # Setup
    engine = MatchingEngine()
    engine.start()

    # Test
    result = run_scenario(path, engine)

    # Validation
    assert result.ok, f"\n{result.diff}"
