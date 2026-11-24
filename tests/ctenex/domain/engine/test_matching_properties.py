"""Stateful property tests for the in-memory matching engine.

Hypothesis generates random sequences of place and cancel operations. Invariants
(state properties that hold between any two operations) are asserted after every
step; operation postconditions are asserted inside the rule that triggers them.
A failing sequence is shrunk to a minimal counterexample.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from loguru import logger

from ctenex.domain.commands import (
    CancelOrder,
    PlaceLimitOrder,
    PlaceMarketOrder,
    PlaceOrder,
)
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import ContractId, LimitOrder, Order, OrderId, Trade
from ctenex.domain.enums import (
    OpenOrderStatus,
    OrderSide,
    ProcessedOrderStatus,
)
from ctenex.domain.outcomes import CancelOrderOutcome
from ctenex.domain.rules.orders import broken_order_rules
from ctenex.seed import SEEDED_CONTRACTS

TRADERS = [uuid4() for _ in range(3)]  # few traders, so self-matches are common

# A narrow price band, so generated orders cross often
prices = st.integers(min_value=95, max_value=105).map(Decimal)
quantities = st.integers(min_value=1, max_value=10).map(Decimal)
traders = st.sampled_from(TRADERS)
sides = st.sampled_from([OrderSide.BUY, OrderSide.SELL])
# Several contracts, so orders on one must never touch the book of another
contracts = st.sampled_from(list(SEEDED_CONTRACTS))


class MatchingEngineMachine(RuleBasedStateMachine):
    @initialize()
    def start_engine(self):
        logger.disable("ctenex")  # a trace per generated step is noise here
        self.engine = MatchingEngine()
        self.engine.start(SEEDED_CONTRACTS)
        # Ids are numbered across every contract here, so they also key these maps
        self.orders: dict[OrderId, Order] = {}  # every order ever placed
        self.limit: dict[
            OrderId,
            Decimal | None,
        ] = {}  # its limit price (None = market)
        self.sequence: dict[OrderId, int] = {}  # arrival order
        self.trades: list[Trade] = []

    def teardown(self):
        logger.enable("ctenex")

    # Operations

    def _place(self, command: PlaceOrder, price: Decimal | None):
        order_id = len(self.orders) + 1
        self.limit[order_id] = price
        self.sequence[order_id] = len(self.sequence)

        placed_order_outcome = self.engine.place_order(
            command,
            sequence=order_id,
            placed_at=datetime.now(UTC),
        )
        order = placed_order_outcome.order
        self.orders[order.id] = order

        self._check_trades(order, placed_order_outcome.trades)
        self._check_remainder(order)
        self.trades.extend(placed_order_outcome.trades)

    @rule(
        contract=contracts,
        side=sides,
        price=prices,
        quantity=quantities,
        trader=traders,
    )
    def place_limit(self, contract, side, price, quantity, trader):
        command = PlaceLimitOrder(
            contract_id=contract,
            trader_id=trader,
            side=side,
            price=price,
            quantity=quantity,
        )
        self._place(command, price)

    @rule(contract=contracts, side=sides, quantity=quantities, trader=traders)
    def place_market(self, contract, side, quantity, trader):
        command = PlaceMarketOrder(
            contract_id=contract,
            trader_id=trader,
            side=side,
            quantity=quantity,
        )
        self._place(command, None)

    @precondition(lambda self: self.orders)
    @rule(data=st.data())
    def cancel(self, data):
        order = data.draw(st.sampled_from(list(self.orders.values())))
        was_resting = order.id in self._book(order.contract_id).orders_by_id

        cancel_order_result = self.engine.cancel_order(
            CancelOrder(contract_id=order.contract_id, order_id=order.id),
        )

        # Only a resting order can be cancelled
        assert isinstance(cancel_order_result, CancelOrderOutcome) == was_resting
        assert order.id not in self._book(order.contract_id).orders_by_id

    # Operation postconditions

    def _check_trades(self, incoming: Order, trades: list[Trade]):
        # Named by the cycle and their place in it, at the cycle's time
        assert [t.fill for t in trades] == list(range(1, len(trades) + 1))
        for t in trades:
            assert t.sequence == incoming.id
            assert t.generated_at == incoming.placed_at
        for t in trades:
            buy, sell = self.orders[t.buy_order_id], self.orders[t.sell_order_id]
            assert buy.contract_id == sell.contract_id == incoming.contract_id
            assert t.contract_id == incoming.contract_id, "a trade crossed contracts"
            assert buy.trader_id != sell.trader_id, "a trader traded with themselves"
            assert t.quantity > 0
            # Each side's limit price is respected, and the price is the resting one
            buy_limit, sell_limit = self.limit[buy.id], self.limit[sell.id]
            if buy_limit is not None:
                assert t.price <= buy_limit
            if sell_limit is not None:
                assert t.price >= sell_limit
            resting = sell if incoming.id == buy.id else buy
            assert t.price == self.limit[resting.id]

        # Price priority, then time priority: the incoming order walks the book
        # from the best price, oldest first within a price
        resting_keys = [
            (
                t.price,
                self.sequence[
                    t.sell_order_id
                    if incoming.side == OrderSide.BUY
                    else t.buy_order_id
                ],
            )
            for t in trades
        ]
        if incoming.side == OrderSide.BUY:
            assert resting_keys == sorted(resting_keys)
        else:
            assert resting_keys == sorted(resting_keys, key=lambda k: (-k[0], k[1]))

    def _check_remainder(self, order: Order):
        book = self._book(order.contract_id)
        # A reason is recorded exactly when the order is cancelled
        assert (order.cancel_reason is not None) == (
            order.status == ProcessedOrderStatus.CANCELLED
        )
        if order.remaining_quantity == 0:
            assert order.status == ProcessedOrderStatus.FILLED
            return

        if order.status == ProcessedOrderStatus.CANCELLED:
            # Cancelled orders never rest. A limit order is cancelled only by reaching
            # its own trader's order, which is then the next one it could trade with.
            # A market order is cancelled whatever remains: no liquidity, or the same.
            assert order.id not in book.orders_by_id
            front = self._next_counterparty(order)
            if isinstance(order, LimitOrder):
                assert front is not None and front.trader_id == order.trader_id
                if order.side == OrderSide.BUY:
                    assert front.price <= order.price
                else:
                    assert front.price >= order.price
            else:
                assert front is None or front.trader_id == order.trader_id
        else:
            # What is left of a live order rests, and only a limit order can be live
            assert isinstance(order, LimitOrder)
            assert order.status in (
                OpenOrderStatus.OPEN,
                OpenOrderStatus.PARTIALLY_FILLED,
            )
            assert order.id in book.orders_by_id

    def _next_counterparty(self, order: Order) -> LimitOrder | None:
        """The first resting order on the other side, as the book stands now."""
        book = self._book(order.contract_id)
        if order.side == OrderSide.BUY:
            queues, prices, sign = book.ask_queues, book.asks, 1
        else:
            queues, prices, sign = book.bid_queues, book.bids, -1
        if not prices:
            return None
        return next(iter(queues[sign * prices[0]].values()))

    # State invariants, checked after every step

    def _book(self, contract: ContractId):
        return self.engine.order_books[contract]

    def _books(self):
        return [self._book(contract) for contract in SEEDED_CONTRACTS]

    @staticmethod
    def _resting(book) -> list[LimitOrder]:
        return [
            o
            for q in (*book.bid_queues.values(), *book.ask_queues.values())
            for o in q.values()
        ]

    @invariant()
    def every_order_keeps_the_order_rules(self):
        # Fills and cancels are not checked as they happen, so they are here
        for o in self.orders.values():
            assert broken_order_rules(o) == ()

    @invariant()
    def quantity_is_conserved(self):
        traded: dict[OrderId, Decimal] = {}
        for t in self.trades:
            for order_id in (t.buy_order_id, t.sell_order_id):
                traded[order_id] = traded.get(order_id, Decimal(0)) + t.quantity
        for o in self.orders.values():
            assert o.quantity - o.remaining_quantity == traded.get(o.id, 0)

    @invariant()
    def only_live_orders_rest_and_the_indexes_agree(self):
        for contract in SEEDED_CONTRACTS:
            book = self._book(contract)
            resting = self._resting(book)
            assert {o.id for o in resting} == set(book.orders_by_id)
            assert len(resting) == len(book.orders_by_id)
            for o in resting:
                assert o.contract_id == contract, "an order rests in another book"
                assert o.remaining_quantity > 0
                assert o.status in (
                    OpenOrderStatus.OPEN,
                    OpenOrderStatus.PARTIALLY_FILLED,
                )
            assert set(book.bid_queues) == {-k for k in book.bids}
            assert set(book.ask_queues) == set(book.asks)
            assert all(book.bid_queues.values()) and all(book.ask_queues.values())

    @invariant()
    def orders_rest_in_arrival_order_within_a_price(self):
        for book in self._books():
            for queue in (*book.bid_queues.values(), *book.ask_queues.values()):
                seqs = [self.sequence[order_id] for order_id in queue]
                assert seqs == sorted(seqs)

    @invariant()
    def the_book_is_never_crossed(self):
        # Self-trade prevention cancels the incoming order, so no bid meets an ask
        for book in self._books():
            if book.bids and book.asks:
                assert -next(iter(book.bids)) < next(iter(book.asks))


TestMatchingEngineProperties = MatchingEngineMachine.TestCase
