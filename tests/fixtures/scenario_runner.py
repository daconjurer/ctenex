"""Run a declarative YAML scenario against a matching engine and diff the outcome.

A scenario is a list of steps (`place` or `cancel`) with optional per-step expectations
and an optional expected final book. Orders and traders are named; the runner derives
stable trader UUIDs from the names, numbers each step's cycle with the step's number
and gives it an increasing `placed_at`, so time priority is deterministic. An order is
known by the id the engine gives it, so the same scenario also runs through a
dispatcher that numbers cycles its own way. See docs/dev-tools.md.
"""

import difflib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Required, Self, TypedDict, cast
from uuid import NAMESPACE_OID, UUID, uuid5

import yaml
from loguru import logger
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from ctenex.domain.commands import (
    CancelOrder,
    PlaceLimitOrder,
    PlaceMarketOrder,
    PlaceOrder,
)
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, Order, OrderId
from ctenex.domain.enums import OrderSide, OrderType
from ctenex.domain.outcomes import OrderNotLive
from ctenex.seed import UK_BL_MAR_25

CONTRACT = UK_BL_MAR_25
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
    contract: ContractId = CONTRACT  # the book the final `expect_book` describes
    side: OrderSide
    type: OrderType = OrderType.LIMIT
    price: Decimal | None = None
    quantity: Decimal

    @model_validator(mode="after")
    def only_a_limit_order_has_a_price(self) -> Self:
        if (self.type == OrderType.LIMIT) != (self.price is not None):
            raise ValueError(
                "a limit order needs a `price`, and a market order has none",
            )
        return self

    def command(self) -> PlaceOrder:
        """The place command this step sends."""
        fields = {
            "contract_id": self.contract,
            "trader_id": _uid(self.trader),
            "side": self.side,
            "quantity": self.quantity,
        }
        if self.price is None:
            return PlaceMarketOrder(**fields)
        return PlaceLimitOrder(**fields, price=self.price)


class ExpectedTrade(_Strict):
    """A trade the step must produce, identified by the buy and sell order names."""

    buy: str
    sell: str
    price: Decimal
    quantity: Decimal


class Expect(_Strict):
    """What a step must produce; unset fields are not checked."""

    status: str | None = None
    cancel_reason: str | None = None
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
    cancel_reason: str | None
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


CheckValue = str | list[TradeOutcome] | BookOutcome | None


@dataclass(frozen=True)
class Check:
    """One expectation compared with what happened; `step` is None for the final book."""

    step: int | None
    name: str
    label: str
    expected: CheckValue
    actual: CheckValue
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

    def _fold(self, pick: Callable[[Check], CheckValue]) -> Outcome:
        """Nest the checks as steps -> step N -> field, plus the final book."""
        steps: dict[str, dict[str, CheckValue]] = {}
        book: BookOutcome | None = None
        for c in self.checks:
            if c.step is None:
                book = cast(BookOutcome, pick(c))
            else:
                steps.setdefault(f"step {c.step}", {})[c.name] = pick(c)
        return cast(
            Outcome,
            {"steps": steps, **({"book": book} if book is not None else {})},
        )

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
            ),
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


def _reason(order: Order) -> str | None:
    return order.cancel_reason.value if order.cancel_reason else None


def _book_line(book: BookOutcome) -> str:
    def side(orders: list[RestingOutcome]) -> str:
        return (
            ", ".join(f"{o['id']} {o['remaining']}@{o['price']}" for o in orders) or "-"
        )

    return f"book  bids: {side(book['bids'])}  asks: {side(book['asks'])}"


def _trade(buy: str, sell: str, price: Decimal, quantity: Decimal) -> TradeOutcome:
    return {"buy": buy, "sell": sell, "price": _num(price), "quantity": _num(quantity)}


class _ScenarioRunner:
    """Executes one scenario against an engine, step by step, and collects the result."""

    def __init__(self, path: Path, engine: MatchingEngine):
        self.path = path
        self.engine = engine
        # An order's key (contract, id) -> the scenario's name for it, and back
        self.names: dict[tuple[ContractId, OrderId], str] = {}
        self.keys: dict[str, tuple[ContractId, OrderId]] = {}

    def run(self) -> ScenarioResult:
        scenario = load_scenario(self.path)
        runs = [
            self._run_step(no, step) for no, step in enumerate(scenario.steps, start=1)
        ]
        final = (
            [self._check_book(scenario.expect_book, self._snapshot())]
            if scenario.expect_book
            else []
        )
        return ScenarioResult(scenario.name, scenario.description, runs, final)

    def _run_step(self, no: int, step: Step) -> StepRun:
        where = f"{self.path.name} step {no}"
        if step.place:
            action, outcome = self._place(where, no, step.place)
        else:
            assert step.cancel is not None
            action, outcome = self._cancel(where, step.cancel)
        expect = step.expect or Expect()
        checks = [
            c
            for check in (
                self._check_status,
                self._check_cancel_reason,
                self._check_trades,
            )
            if (c := check(no, expect, outcome))
        ]
        return StepRun(no, action, outcome, self._snapshot(), checks)

    # Step execution: each returns the action text and the outcome.

    def _place(self, where: str, no: int, p: Place) -> tuple[str, StepOutcome]:
        if p.id in self.keys:
            raise ScenarioError(f"{where}: duplicate order id {p.id!r}")
        placed_order_outcome = self.engine.place_order(
            p.command(),
            sequence=no,
            placed_at=START + timedelta(milliseconds=no),
        )
        placed = placed_order_outcome.order
        self.keys[p.id] = (placed.contract_id, placed.id)
        self.names[self.keys[p.id]] = p.id
        price = f" @ {_num(p.price)}" if p.price is not None else ""
        action = (
            f"{p.trader} places {p.side.value.upper()} {p.type.value} "
            f"{_num(p.quantity)}{price}"
        )
        return action, {
            "status": placed_order_outcome.order.status.value,
            "cancel_reason": _reason(placed_order_outcome.order),
            "trades": [
                _trade(
                    self.names[t.contract_id, t.buy_order_id],
                    self.names[t.contract_id, t.sell_order_id],
                    t.price,
                    t.quantity,
                )
                for t in placed_order_outcome.trades
            ],
        }

    def _cancel(self, where: str, order: str) -> tuple[str, StepOutcome]:
        # An unknown name is refused below, as an order not resting
        contract_id, order_id = self.keys.get(order, (CONTRACT, 0))
        cancel_order_result = self.engine.cancel_order(
            CancelOrder(contract_id=contract_id, order_id=order_id),
        )
        if isinstance(cancel_order_result, OrderNotLive):
            raise ScenarioError(f"{where}: cannot cancel {order!r}: not resting")
        cancelled = cancel_order_result.order
        return f"cancel {order}", {
            "status": cancelled.status.value,
            "cancel_reason": _reason(cancelled),
        }

    def _snapshot(self) -> BookOutcome:
        book = self.engine.order_books[CONTRACT]

        def level(queues: dict, reverse: bool) -> list[RestingOutcome]:
            return [
                _resting(self.names[o.contract_id, o.id], price, o.remaining_quantity)
                for price in sorted(queues, reverse=reverse)
                for o in queues[price].values()
            ]

        return {
            "bids": level(book.bid_queues, reverse=True),
            "asks": level(book.ask_queues, reverse=False),
        }

    # Checks: one per expectation field, None when the step does not set it.

    @staticmethod
    def _check_status(no: int, expect: Expect, outcome: StepOutcome) -> Check | None:
        if expect.status is None:
            return None
        got = outcome.get("status")
        return Check(
            no,
            "status",
            f"expect status {expect.status}",
            expect.status,
            got,
            f"got {got}",
        )

    @staticmethod
    def _check_cancel_reason(
        no: int,
        expect: Expect,
        outcome: StepOutcome,
    ) -> Check | None:
        if expect.cancel_reason is None:
            return None
        got = outcome.get("cancel_reason")
        return Check(
            no,
            "cancel_reason",
            f"expect cancel_reason {expect.cancel_reason}",
            expect.cancel_reason,
            got,
            f"got {got}",
        )

    @staticmethod
    def _check_trades(no: int, expect: Expect, outcome: StepOutcome) -> Check | None:
        if expect.trades is None:
            return None
        want = [_trade(t.buy, t.sell, t.price, t.quantity) for t in expect.trades]
        return Check(no, "trades", "expect trades", want, outcome.get("trades"))

    @staticmethod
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
        return _ScenarioRunner(path, engine).run()
    finally:
        logger.enable("ctenex")
