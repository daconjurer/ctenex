from pathlib import Path

import pytest

from ctenex.domain.in_memory.matching_engine.model import MatchingEngine
from tests.fixtures.scenario_runner import ScenarioError, run_scenario

PASSING = """
name: exact fill
steps:
  - place: {id: s1, trader: alice, side: sell, type: limit, price: "100", quantity: "5"}
  - place: {id: b1, trader: bob, side: buy, type: limit, price: "100", quantity: "5"}
    expect:
      status: filled
      trades:
        - {buy: b1, sell: s1, price: "100", quantity: "5"}
expect_book: {bids: [], asks: []}
"""


@pytest.fixture
def engine():
    engine = MatchingEngine()
    engine.start()
    yield engine
    engine.stop()


def run(tmp_path: Path, engine: MatchingEngine, text: str):
    path = tmp_path / "scenario.yaml"
    path.write_text(text)
    return run_scenario(path, engine)


class TestRunScenario:
    def test_matching_expectations_pass(self, tmp_path, engine):
        # Test
        result = run(tmp_path, engine, PASSING)

        # Validation
        assert result.ok, result.diff

    def test_wrong_trade_price_fails_with_readable_diff(self, tmp_path, engine):
        # Setup
        text = PASSING.replace(
            '- {buy: b1, sell: s1, price: "100"', '- {buy: b1, sell: s1, price: "99"'
        )

        # Test
        result = run(tmp_path, engine, text)

        # Validation
        assert not result.ok
        assert "step 2" in result.diff
        assert "-      price: '99'" in result.diff
        assert "+      price: '100'" in result.diff

    def test_wrong_final_book_fails(self, tmp_path, engine):
        # Setup
        text = PASSING.replace(
            "expect_book: {bids: [], asks: []}",
            'expect_book: {bids: [{id: b1, price: "100", remaining: "5"}], asks: []}',
        )

        # Test
        result = run(tmp_path, engine, text)

        # Validation
        assert not result.ok
        assert "book" in result.diff

    def test_cancel_removes_order_from_book(self, tmp_path, engine):
        # Setup
        text = """
name: cancel
steps:
  - place: {id: s1, trader: alice, side: sell, type: limit, price: "100", quantity: "5"}
  - cancel: s1
    expect: {status: cancelled}
expect_book: {bids: [], asks: []}
"""

        # Test
        result = run(tmp_path, engine, text)

        # Validation
        assert result.ok, result.diff

    @pytest.mark.parametrize(
        "text",
        [
            "name: x\nsteps: []\nbogus: 1",
            "name: x\nsteps:\n  - place: {id: a, trader: t, side: sideways, type: limit,"
            ' price: "1", quantity: "1"}',
            "name: x\nsteps:\n  - cancel: nobody",
            "name: x\nsteps:\n  - cancel: a\n    place: {id: a, trader: t, side: buy,"
            ' type: limit, price: "1", quantity: "1"}',
            "name: x\nsteps:\n"
            '  - place: {id: a, trader: t, side: buy, type: limit, price: "1", quantity: "1"}\n'
            '  - place: {id: a, trader: t, side: buy, type: limit, price: "1", quantity: "1"}',
        ],
        ids=[
            "unknown-field",
            "bad-enum",
            "cancel-unknown-order",
            "step-with-two-actions",
            "duplicate-order-id",
        ],
    )
    def test_malformed_scenario_raises(self, tmp_path, engine, text):
        # Test / Validation
        with pytest.raises(ScenarioError, match="scenario.yaml"):
            run(tmp_path, engine, text)
