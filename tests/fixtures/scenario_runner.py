"""Run a declarative YAML scenario against a matching engine and diff the outcome.

A scenario is a list of steps (`place` or `cancel`) with optional per-step expectations
and an optional expected final book. Orders and traders are named; the runner derives
stable UUIDs from the names and gives each step an increasing `placed_at`, so time
priority is deterministic. See docs/dev-tools.md.
"""

import difflib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Callable, Required, Self, TypedDict, cast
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
    status: Required[str]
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


@dataclass(frozen=True)
class Check:
    """One expectation compared with what happened; `step` is None for the final book."""

    step: int | None
    name: str
    label: str
    expected: object
    actual: object
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.expected == self.actual

    @property
    def line(self) -> str:
        if self.ok:
            return f"{self.label}  ok"
        return f"{self.label}  FAIL" + (f" ({self.detail})" if self.detail else "")


@dataclass(frozen=True)
class StepRun:
    """What one step did: the action, its outcome, the book after it and its checks."""

    no: int
    action: str
    outcome: StepOutcome
    book: BookOutcome
    checks: list[Check]


@dataclass(frozen=True)
class ScenarioResult:
    """A finished run. Everything else (verdict, diff, narration) is derived from it."""

    name: str
    description: str | None
    runs: list[StepRun]
    final_checks: list[Check]

    @property
    def checks(self) -> list[Check]:
        return [c for r in self.runs for c in r.checks] + self.final_checks

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def expected(self) -> Outcome:
        return self._fold(lambda c: c.expected)

    @property
    def actual(self) -> Outcome:
        return self._fold(lambda c: c.actual)

    def _fold(self, pick: Callable[[Check], object]) -> Outcome:
        """Nest the checks as steps -> step N -> field, plus the final book."""
        steps: dict[str, dict[str, object]] = {}
        book: dict[str, object] = {}
        for c in self.checks:
            if c.step is None:
                book = cast(dict[str, object], pick(c))
            else:
                steps.setdefault(f"step {c.step}", {})[c.name] = pick(c)
        return cast(Outcome, {"steps": steps, **({"book": book} if book else {})})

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
    def trace(self) -> list[str]:
        lines: list[str] = []
        for r in self.runs:
            lines.append(f"step {r.no}  {r.action} -> {r.outcome['status']}")
            lines += [
                f"        trade  {t['buy']} buys from {t['sell']}: "
                f"{t['quantity']} @ {t['price']}"
                for t in r.outcome.get("trades", [])
            ]
            lines += [f"        {c.line}" for c in r.checks]
            lines.append(f"        {_book_line(r.book)}")
        return lines + [c.line for c in self.final_checks]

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


def _book_line(book: BookOutcome) -> str:
    def side(orders: list[RestingOutcome]) -> str:
        return (
            ", ".join(f"{o['id']} {o['remaining']}@{o['price']}" for o in orders) or "-"
        )

    return f"book  bids: {side(book['bids'])}  asks: {side(book['asks'])}"


def _trade(buy: str, sell: str, price: Decimal, quantity: Decimal) -> TradeOutcome:
    return {"buy": buy, "sell": sell, "price": _num(price), "quantity": _num(quantity)}


# Step execution: each returns the action text and the outcome.


def _place(
    engine: MatchingEngine, names: dict[UUID, str], where: str, step_no: int, p: Place
) -> tuple[str, StepOutcome]:
    order_id = _uid(p.id)
    if order_id in names:
        raise ScenarioError(f"{where}: duplicate order id {p.id!r}")
    names[order_id] = p.id
    result = engine.add_order(
        Order(
            id=order_id,
            contract_id=CONTRACT,
            trader_id=_uid(p.trader),
            side=p.side,
            type=p.type,
            price=p.price,
            quantity=p.quantity,
            placed_at=START + timedelta(milliseconds=step_no),
        )
    )
    price = f" @ {_num(p.price)}" if p.price is not None else ""
    action = (
        f"{p.trader} places {p.side.value.upper()} {p.type.value} "
        f"{_num(p.quantity)}{price}"
    )
    return action, {
        "status": result.order.status.value,
        "trades": [
            _trade(names[t.buy_order_id], names[t.sell_order_id], t.price, t.quantity)
            for t in result.trades
        ],
    }


def _cancel(engine: MatchingEngine, where: str, order: str) -> tuple[str, StepOutcome]:
    cancelled = engine.cancel_order(_uid(order))
    if cancelled is None:
        raise ScenarioError(f"{where}: cannot cancel {order!r}: not resting")
    return f"cancel {order}", {"status": cancelled.status.value}


# Checks: one function per expectation field, None when the step does not set it.


def _check_status(no: int, expect: Expect, outcome: StepOutcome) -> Check | None:
    if expect.status is None:
        return None
    got = outcome.get("status")
    return Check(
        no, "status", f"expect status {expect.status}", expect.status, got, f"got {got}"
    )


def _check_trades(no: int, expect: Expect, outcome: StepOutcome) -> Check | None:
    if expect.trades is None:
        return None
    want = [_trade(t.buy, t.sell, t.price, t.quantity) for t in expect.trades]
    return Check(no, "trades", "expect trades", want, outcome.get("trades"))


STEP_CHECKS = (_check_status, _check_trades)


def _check_book(expect: ExpectedBook, got: BookOutcome) -> Check:
    want: BookOutcome = {
        "bids": [_resting(o.id, o.price, o.remaining) for o in expect.bids],
        "asks": [_resting(o.id, o.price, o.remaining) for o in expect.asks],
    }
    return Check(None, "book", "final book", want, got)


def run_scenario(path: Path, engine: MatchingEngine) -> ScenarioResult:
    """Run the scenario at `path` against a started `engine`."""
    logger.disable("ctenex")  # the trace in the result replaces the engine's debug log
    try:
        return _run(path, engine)
    finally:
        logger.enable("ctenex")


def _run(path: Path, engine: MatchingEngine) -> ScenarioResult:
    scenario = load_scenario(path)
    names: dict[UUID, str] = {}
    runs: list[StepRun] = []

    for no, step in enumerate(scenario.steps, start=1):
        where = f"{path.name} step {no}"
        if step.place:
            action, outcome = _place(engine, names, where, no, step.place)
        else:
            assert step.cancel is not None
            action, outcome = _cancel(engine, where, step.cancel)
        expect = step.expect or Expect()
        checks = [c for check in STEP_CHECKS if (c := check(no, expect, outcome))]
        runs.append(StepRun(no, action, outcome, _snapshot(engine, names), checks))

    final = (
        [_check_book(scenario.expect_book, _snapshot(engine, names))]
        if scenario.expect_book
        else []
    )
    return ScenarioResult(scenario.name, scenario.description, runs, final)
