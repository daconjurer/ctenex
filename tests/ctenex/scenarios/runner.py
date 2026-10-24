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
from typing import Any, Self
from uuid import NAMESPACE_OID, UUID, uuid5

import yaml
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
    model_config = ConfigDict(extra="forbid")


class Place(_Strict):
    id: str
    trader: str
    side: OrderSide
    type: OrderType = OrderType.LIMIT
    price: Decimal | None = None
    quantity: Decimal


class ExpectedTrade(_Strict):
    buy: str
    sell: str
    price: Decimal
    quantity: Decimal


class Expect(_Strict):
    status: str | None = None
    trades: list[ExpectedTrade] | None = None


class Step(_Strict):
    place: Place | None = None
    cancel: str | None = None
    expect: Expect | None = None

    @model_validator(mode="after")
    def exactly_one_action(self) -> Self:
        if (self.place is None) == (self.cancel is None):
            raise ValueError("a step needs exactly one of `place` or `cancel`")
        return self


class RestingOrder(_Strict):
    id: str
    price: Decimal
    remaining: Decimal


class ExpectedBook(_Strict):
    bids: list[RestingOrder] = []
    asks: list[RestingOrder] = []


class Scenario(_Strict):
    name: str
    steps: list[Step]
    expect_book: ExpectedBook | None = None


@dataclass
class ScenarioResult:
    name: str
    expected: dict[str, Any]
    actual: dict[str, Any]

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


def _num(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _uid(name: str) -> UUID:
    return uuid5(NAMESPACE_OID, name)


def load_scenario(path: Path) -> Scenario:
    try:
        return Scenario.model_validate(yaml.safe_load(path.read_text()))
    except (yaml.YAMLError, ValidationError) as e:
        raise ScenarioError(f"{path.name}: {e}") from e


def _snapshot(engine: MatchingEngine, names: dict[UUID, str]) -> dict[str, Any]:
    book = engine.order_books[CONTRACT]

    def level(queues: dict, reverse: bool) -> list[dict[str, str]]:
        return [
            {
                "id": names[o.id],
                "price": _num(price),
                "remaining": _num(o.remaining_quantity),
            }
            for price in sorted(queues, reverse=reverse)
            for o in queues[price]
        ]

    return {
        "bids": level(book.bid_queues, reverse=True),
        "asks": level(book.ask_queues, reverse=False),
    }


def run_scenario(path: Path, engine: MatchingEngine) -> ScenarioResult:
    """Run the scenario at `path` against a started `engine`."""
    scenario = load_scenario(path)
    names: dict[UUID, str] = {}
    expected: dict[str, Any] = {"steps": {}}
    actual: dict[str, Any] = {"steps": {}}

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
            outcome = {
                "status": result.order.status.value,
                "trades": [
                    {
                        "buy": names[t.buy_order_id],
                        "sell": names[t.sell_order_id],
                        "price": _num(t.price),
                        "quantity": _num(t.quantity),
                    }
                    for t in result.trades
                ],
            }
        else:
            assert step.cancel is not None
            cancelled = engine.cancel_order(_uid(step.cancel))
            if cancelled is None:
                raise fail(step_no, f"cannot cancel {step.cancel!r}: not resting")
            outcome = {"status": cancelled.status.value}

        if step.expect:
            want = step.expect.model_dump(exclude_none=True, mode="json")
            for trade in want.get("trades", []):
                trade["price"] = _num(Decimal(trade["price"]))
                trade["quantity"] = _num(Decimal(trade["quantity"]))
            expected["steps"][f"step {step_no}"] = want
            actual["steps"][f"step {step_no}"] = {k: outcome[k] for k in want}

    if scenario.expect_book:
        want_book = scenario.expect_book.model_dump(mode="json")
        for side in want_book.values():
            for resting in side:
                resting["price"] = _num(Decimal(resting["price"]))
                resting["remaining"] = _num(Decimal(resting["remaining"]))
        expected["book"] = want_book
        actual["book"] = _snapshot(engine, names)

    return ScenarioResult(scenario.name, expected, actual)
