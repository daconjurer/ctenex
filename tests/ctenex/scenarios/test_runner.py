from pathlib import Path

import pytest

from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.seed import SEEDED_CONTRACTS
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
    engine.start(SEEDED_CONTRACTS)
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
            '- {buy: b1, sell: s1, price: "100"',
            '- {buy: b1, sell: s1, price: "99"',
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

    def test_report_narrates_each_step(self, tmp_path, engine):
        # Setup
        text = PASSING.replace(
            "name: exact fill",
            "name: exact fill\ndescription: equal prices cross and both orders leave the book",
        )

        # Test
        report = run(tmp_path, engine, text).report

        # Validation
        assert "exact fill" in report
        assert "equal prices cross" in report
        assert "step 1  alice places SELL limit 5 @ 100 -> open" in report
        assert "step 2  bob places BUY limit 5 @ 100 -> filled" in report
        assert "trade  b1 buys from s1: 5 @ 100" in report
        assert "asks: s1 5@100" in report
        assert "expect trades  ok" in report
        assert "final book  ok" in report

    def test_report_flags_a_failed_expectation(self, tmp_path, engine):
        # Setup
        text = PASSING.replace("status: filled", "status: open")

        # Test
        report = run(tmp_path, engine, text).report

        # Validation
        assert "expect status open  FAIL (got filled)" in report

    def test_report_covers_cancel_and_market_orders(self, tmp_path, engine):
        # Setup
        text = """
name: cancel and market
steps:
  - place: {id: s1, trader: alice, side: sell, type: limit, price: "100", quantity: "5"}
  - cancel: s1
  - place: {id: m1, trader: bob, side: buy, type: market, quantity: "5"}
expect_book: {bids: [], asks: []}
"""

        # Test
        report = run(tmp_path, engine, text).report

        # Validation
        assert "step 2  cancel s1 -> cancelled" in report
        assert "step 3  bob places BUY market 5 -> cancelled" in report

    @pytest.mark.parametrize(
        "text",
        [
            "name: x\nsteps: []\nbogus: 1",
            (
                "name: x\nsteps:\n  - place: {id: a, trader: t, side: sideways, type: limit,"
                ' price: "1", quantity: "1"}'
            ),
            "name: x\nsteps:\n  - cancel: nobody",
            (
                "name: x\nsteps:\n  - cancel: a\n    place: {id: a, trader: t, side: buy,"
                ' type: limit, price: "1", quantity: "1"}'
            ),
            (
                "name: x\nsteps:\n"
                '  - place: {id: a, trader: t, side: buy, type: limit, price: "1", quantity: "1"}\n'
                '  - place: {id: a, trader: t, side: buy, type: limit, price: "1", quantity: "1"}'
            ),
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
