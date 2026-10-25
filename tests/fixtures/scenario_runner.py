"""Run a declarative YAML scenario against a matching engine and diff the outcome.

A scenario is a list of steps (`place` or `cancel`) with optional per-step expectations
and an optional expected final book. Orders and traders are named; the runner derives
stable UUIDs from the names and gives each step an increasing `placed_at`, so time
priority is deterministic. See docs/dev-tools.md.
"""

import difflib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Self, TypedDict, cast
from uuid import NAMESPACE_OID, UUID, uuid5

import yaml
from loguru import logger
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from ctenex.domain.contracts import ContractCode
from ctenex.domain.entities import OrderSide, OrderType
from ctenex.domain.in_memory.matching_engine.model import MatchingEngine
from ctenex.domain.order_book.order.model import Order

CONTRACT = ContractCode.UK_BL_MAR_25
START = datetime(2025, 1, 1, tzinfo=UTC)


class ScenarioError(Exception):
    """The scenario file is malformed or references something that does not exist."""


class _Strict(BaseModel):
    """Base for scenario models: unknown fields are errors, so typos fail loudly."""

    model_config = ConfigDict(extra="forbid")


class Place(_Strict):
    """A new order submitted by a named trader; `id` is the scenario's name for it."""

    id: str
    trader: str
    side: OrderSide
    type: OrderType = OrderType.LIMIT
    price: Decimal | None = None
    quantity: Decimal


class ExpectedTrade(_Strict):
    """A trade the step must produce, identified by the buy and sell order names."""

    buy: str
    sell: str
    price: Decimal
    quantity: Decimal


class Expect(_Strict):
    """What a step must produce; unset fields are not checked."""

    status: str | None = None
    trades: list[ExpectedTrade] | None = None


class Step(_Strict):
    """One action (`place` or `cancel`) with optional expectations on its outcome."""

    place: Place | None = None
    cancel: str | None = None
    expect: Expect | None = None

    @model_validator(mode="after")
    def exactly_one_action(self) -> Self:
        if (self.place is None) == (self.cancel is None):
            raise ValueError("a step needs exactly one of `place` or `cancel`")
        return self


class RestingOrder(_Strict):
    """An order expected to be resting in the book, with its unfilled quantity."""

    id: str
    price: Decimal
    remaining: Decimal


class ExpectedBook(_Strict):
    """The resting orders per side, best price first and in time order within a price."""

    bids: list[RestingOrder] = []
    asks: list[RestingOrder] = []


class Scenario(_Strict):
    """A named sequence of steps and the final book they should leave."""

    name: str
    description: str | None = None
    steps: list[Step]
    expect_book: ExpectedBook | None = None


class TradeOutcome(TypedDict):
    buy: str
    sell: str
    price: str
    quantity: str


class StepOutcome(TypedDict, total=False):
    status: str
    trades: list[TradeOutcome]


class RestingOutcome(TypedDict):
    id: str
    price: str
    remaining: str


class BookOutcome(TypedDict):
    bids: list[RestingOutcome]
    asks: list[RestingOutcome]


class Outcome(TypedDict, total=False):
    steps: dict[str, StepOutcome]
    book: BookOutcome


@dataclass
class ScenarioResult:
    """Expected and actual outcome of a run, normalized to plain strings for diffing."""

    name: str
    expected: Outcome
    actual: Outcome
    description: str | None = None
    trace: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.expected == self.actual

    @property
    def diff(self) -> str:
        """Unified diff of expected vs actual (whole file, so step labels show)."""
        return "".join(
            difflib.unified_diff(
                yaml.safe_dump(self.expected, sort_keys=False).splitlines(True),
                yaml.safe_dump(self.actual, sort_keys=False).splitlines(True),
                fromfile=f"{self.name} (expected)",
                tofile=f"{self.name} (actual)",
                n=10_000,
            )
        )

    @property
    def report(self) -> str:
        """Narrated run: the scenario, each step and check, then the diff if it failed."""
        head = [f"scenario: {self.name}"]
        if self.description:
            head.append(f"why: {self.description}")
        return "\n".join([*head, "", *self.trace, *([self.diff] if self.diff else [])])


def _num(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _uid(name: str) -> UUID:
    return uuid5(NAMESPACE_OID, name)


def load_scenario(path: Path) -> Scenario:
    try:
        return Scenario.model_validate(yaml.safe_load(path.read_text()))
    except (yaml.YAMLError, ValidationError) as e:
        raise ScenarioError(f"{path.name}: {e}") from e


def _resting(order_name: str, price: Decimal, remaining: Decimal) -> RestingOutcome:
    return {"id": order_name, "price": _num(price), "remaining": _num(remaining)}


def _snapshot(engine: MatchingEngine, names: dict[UUID, str]) -> BookOutcome:
    book = engine.order_books[CONTRACT]

    def level(queues: dict, reverse: bool) -> list[RestingOutcome]:
        return [
            _resting(names[o.id], price, o.remaining_quantity)
            for price in sorted(queues, reverse=reverse)
            for o in queues[price]
        ]

    return {
        "bids": level(book.bid_queues, reverse=True),
        "asks": level(book.ask_queues, reverse=False),
    }


def _trade(buy: str, sell: str, price: Decimal, quantity: Decimal) -> TradeOutcome:
    return {"buy": buy, "sell": sell, "price": _num(price), "quantity": _num(quantity)}


def run_scenario(path: Path, engine: MatchingEngine) -> ScenarioResult:
    """Run the scenario at `path` against a started `engine`."""
    logger.disable("ctenex")  # the trace in the result replaces the engine's debug log
    try:
        return _run(path, engine)
    finally:
        logger.enable("ctenex")


def _book_line(book: BookOutcome) -> str:
    def side(orders: list[RestingOutcome]) -> str:
        return (
            ", ".join(f"{o['id']} {o['remaining']}@{o['price']}" for o in orders) or "-"
        )

    return f"book  bids: {side(book['bids'])}  asks: {side(book['asks'])}"


def _run(path: Path, engine: MatchingEngine) -> ScenarioResult:
    scenario = load_scenario(path)
    trace: list[str] = []
    names: dict[UUID, str] = {}
    expected: Outcome = {"steps": {}}
    actual: Outcome = {"steps": {}}

    def fail(step_no: int, message: str) -> ScenarioError:
        return ScenarioError(f"{path.name} step {step_no}: {message}")

    for step_no, step in enumerate(scenario.steps, start=1):
        if step.place:
            p = step.place
            order_id = _uid(p.id)
            if order_id in names:
                raise fail(step_no, f"duplicate order id {p.id!r}")
            names[order_id] = p.id
            order = Order(
                id=order_id,
                contract_id=CONTRACT,
                trader_id=_uid(p.trader),
                side=p.side,
                type=p.type,
                price=p.price,
                quantity=p.quantity,
                placed_at=START + timedelta(milliseconds=step_no),
            )
            result = engine.add_order(order)
            price = f" @ {_num(p.price)}" if p.price is not None else ""
            action = (
                f"{p.trader} places {p.side.value.upper()} {p.type.value} "
                f"{_num(p.quantity)}{price}"
            )
            outcome: StepOutcome = {
                "status": result.order.status.value,
                "trades": [
                    _trade(
                        names[t.buy_order_id],
                        names[t.sell_order_id],
                        t.price,
                        t.quantity,
                    )
                    for t in result.trades
                ],
            }
        else:
            assert step.cancel is not None
            cancelled = engine.cancel_order(_uid(step.cancel))
            if cancelled is None:
                raise fail(step_no, f"cannot cancel {step.cancel!r}: not resting")
            outcome = {"status": cancelled.status.value}
            action = f"cancel {step.cancel}"

        trace.append(f"step {step_no}  {action} -> {outcome['status']}")
        for t in outcome.get("trades", []):
            trace.append(
                f"        trade  {t['buy']} buys from {t['sell']}: "
                f"{t['quantity']} @ {t['price']}"
            )

        if step.expect:
            want: StepOutcome = {}
            if step.expect.status is not None:
                want["status"] = step.expect.status
            if step.expect.trades is not None:
                want["trades"] = [
                    _trade(t.buy, t.sell, t.price, t.quantity)
                    for t in step.expect.trades
                ]
            # compare only the keys the scenario asked about
            got = cast(StepOutcome, {k: v for k, v in outcome.items() if k in want})
            expected["steps"][f"step {step_no}"] = want
            actual["steps"][f"step {step_no}"] = got
            if "status" in want:
                got_status = got.get("status")
                verdict = (
                    "ok" if got_status == want["status"] else f"FAIL (got {got_status})"
                )
                trace.append(f"        expect status {want['status']}  {verdict}")
            if "trades" in want:
                verdict = "ok" if got.get("trades") == want["trades"] else "FAIL"
                trace.append(f"        expect trades  {verdict}")

        trace.append(f"        {_book_line(_snapshot(engine, names))}")

    if scenario.expect_book:
        book = scenario.expect_book
        expected["book"] = {
            "bids": [_resting(o.id, o.price, o.remaining) for o in book.bids],
            "asks": [_resting(o.id, o.price, o.remaining) for o in book.asks],
        }
        actual["book"] = _snapshot(engine, names)
        verdict = "ok" if expected["book"] == actual["book"] else "FAIL"
        trace.append(f"final book  {verdict}")

    return ScenarioResult(scenario.name, expected, actual, scenario.description, trace)
