import threading
from collections.abc import Callable, Iterable
from datetime import datetime
from functools import wraps
from typing import Concatenate, NamedTuple

from loguru import logger

from ctenex.domain.commands import CancelOrder, PlaceOrder
from ctenex.domain.engine.models import (
    ContractId,
    LimitOrder,
    MarketOrder,
    Order,
    OrderId,
    Trade,
)
from ctenex.domain.engine.order_book.model import OrderBook
from ctenex.domain.engine.transitions import accept, cancel, fill
from ctenex.domain.enums import CancelReason, OrderSide
from ctenex.domain.outcomes import (
    CancelOrderOutcome,
    OrderNotLive,
    PlaceOrderOutcome,
    Result,
)


def _single_thread[**P, R](
    method: Callable[Concatenate["MatchingEngine", P], R],
) -> Callable[Concatenate["MatchingEngine", P], R]:
    """Fail loudly if the engine is used from a thread other than the one that started it."""

    @wraps(method)
    def guarded(self: "MatchingEngine", *args: P.args, **kwargs: P.kwargs) -> R:
        if threading.get_ident() != self.get_thread_id():
            raise RuntimeError(
                "MatchingEngine is not thread-safe: call it from the thread that "
                "started it (writes go through the Dispatcher, on the event loop)",
            )
        return method(self, *args, **kwargs)

    return guarded


class Matched(NamedTuple):
    """What walking the book produced; the incoming order's fate is decided afterwards."""

    trades: list[Trade]
    resting: list[LimitOrder]  # resting orders the walk changed
    self_matched: bool  # the walk stopped at the incoming order's own trader


class MatchingEngine:
    # The version of the matching rules, stamped on each journaled command: a journal
    # replays only on the rules that applied it. Bump it with any change that can make
    # the same commands match differently
    VERSION = 1

    def __init__(self):
        self.order_books: dict[ContractId, OrderBook] = {}
        # start() sets it again before the engine is used
        # pragma: no mutate start
        self._thread = threading.get_ident()
        # pragma: no mutate end

    def get_thread_id(self) -> int:
        return self._thread

    def start(self, contracts: Iterable[ContractId]):
        """Start the matching engine with one order book per contract.

        The engine belongs to the calling thread from here on.
        """
        self._thread = threading.get_ident()
        for contract in contracts:
            self.order_books[contract] = OrderBook(contract)

    def stop(self):
        """Stop the matching engine and clear all order books."""
        self.order_books.clear()

    @_single_thread
    def place_order(
        self,
        command: PlaceOrder,
        *,
        sequence: int,
        placed_at: datetime,
    ) -> PlaceOrderOutcome:
        """Place the order `command` asks for and return it plus any trades.

        `sequence` and `placed_at` are the cycle's, from the shell: the order takes the
        sequence as its id, and every trade of the cycle takes the cycle's time and its
        position in it, so the same book and inputs always give the same trades. The
        engine keeps no trade: they leave in the result, for the journal to store.
        """
        order = accept(command, order_id=sequence, placed_at=placed_at)
        logger.debug("Placing order: {}", order)

        # Try to match the order first
        if order.side == OrderSide.BUY:
            trades, resting, self_matched = self._match_buy_order(order)
        else:
            trades, resting, self_matched = self._match_sell_order(order)

        self._settle_remainder(order, self_matched)

        return PlaceOrderOutcome(order=order, trades=trades, resting=resting)

    def _settle_remainder(self, order: Order, self_matched: bool) -> None:
        """Decide what becomes of what matching left: nothing, a resting order or a cancel.

        Cancel-newest: an order that reached its own trader's order is cancelled.
        Immediate-or-cancel: so is whatever a market order could not fill.
        """
        if order.remaining_quantity == 0:
            return
        if self_matched:
            cancel(order, CancelReason.SELF_TRADE)
        elif isinstance(order, MarketOrder):
            cancel(order, CancelReason.MARKET_REMAINDER)
        else:
            self.order_books[order.contract_id].add_order(order)

    @_single_thread
    def get_orders(self, contract_id: ContractId) -> list[LimitOrder]:
        return self.order_books[contract_id].get_orders()

    @_single_thread
    def get_order(
        self,
        contract_id: ContractId,
        order_id: OrderId,
    ) -> LimitOrder | None:
        """Find a resting order. Filled and cancelled orders are not kept."""
        book = self.order_books.get(contract_id)
        return None if book is None else book.orders_by_id.get(order_id)

    @_single_thread
    def cancel_order(
        self,
        command: CancelOrder,
    ) -> Result[CancelOrderOutcome, OrderNotLive]:
        """Cancel a resting order, or refuse: it is not in its contract's book."""
        not_live = OrderNotLive(
            contract_id=command.contract_id,
            order_id=command.order_id,
        )
        book = self.order_books.get(command.contract_id)
        if book is None:
            return not_live
        order = book.remove_order(command.order_id)
        if order is None:
            return not_live
        cancel(order, CancelReason.USER)
        return CancelOrderOutcome(order=order)

    def _match_buy_order(self, buy_order: Order) -> Matched:
        trades: list[Trade] = []
        resting: list[LimitOrder] = []
        # pragma: no mutate start
        self_match = False  # None is as falsy
        # pragma: no mutate end
        order_book = self.order_books[buy_order.contract_id]

        # Best (lowest) ask price first; filled levels leave the book as the walk goes
        while buy_order.remaining_quantity and order_book.asks:
            best_ask_price = order_book.asks[0]

            # For limit orders, check if the price is acceptable
            if isinstance(buy_order, LimitOrder) and best_ask_price > buy_order.price:
                break

            # Match against the asks at this price, first in time first
            ask_queue = order_book.ask_queues[best_ask_price]
            while buy_order.remaining_quantity and ask_queue:
                sell_order = next(iter(ask_queue.values()))

                # Cancel-newest: reaching the trader's own order ends the incoming one
                if sell_order.trader_id == buy_order.trader_id:
                    self_match = True
                    break

                # Calculate trade quantity
                trade_quantity = min(
                    buy_order.remaining_quantity,
                    sell_order.remaining_quantity,
                )

                # Create and record the trade
                trade = Trade(
                    contract_id=order_book.contract_id,
                    sequence=buy_order.id,
                    fill=len(trades) + 1,
                    buy_order_id=buy_order.id,
                    sell_order_id=sell_order.id,
                    price=best_ask_price,
                    quantity=trade_quantity,
                    generated_at=buy_order.placed_at,
                )
                trades.append(trade)
                resting.append(sell_order)

                fill(buy_order, trade_quantity)
                fill(sell_order, trade_quantity)

                if sell_order.remaining_quantity == 0:
                    del ask_queue[sell_order.id]
                    order_book.orders_by_id.pop(sell_order.id)

            if self_match:
                break

            # If ask queue is empty, remove the price level
            if not ask_queue:
                order_book.ask_queues.pop(best_ask_price)
                order_book.asks.remove(best_ask_price)

        if trades:
            logger.debug("Matched order with ID {}", buy_order.id)
            logger.debug("Generated {} trades:", len(trades))
            for trade in trades:
                logger.debug(trade)

        return Matched(trades, resting, self_match)

    def _match_sell_order(self, sell_order: Order) -> Matched:
        trades: list[Trade] = []
        resting: list[LimitOrder] = []
        # pragma: no mutate start
        self_match = False  # None is as falsy
        # pragma: no mutate end
        order_book = self.order_books[sell_order.contract_id]

        # Best (highest) bid price first; bids are keyed by negative price, and filled
        # levels leave the book as the walk goes
        while sell_order.remaining_quantity and order_book.bids:
            bid_key = order_book.bids[0]
            best_bid_price = -bid_key  # Convert back from negative

            # For limit orders, check if the price is acceptable
            if isinstance(sell_order, LimitOrder) and best_bid_price < sell_order.price:
                break

            # Match against the bids at this price, first in time first
            bid_queue = order_book.bid_queues[best_bid_price]
            while sell_order.remaining_quantity and bid_queue:
                buy_order = next(iter(bid_queue.values()))

                # Cancel-newest: reaching the trader's own order ends the incoming one
                if buy_order.trader_id == sell_order.trader_id:
                    self_match = True
                    break

                # Calculate trade quantity
                trade_quantity = min(
                    sell_order.remaining_quantity,
                    buy_order.remaining_quantity,
                )

                # Create and record the trade
                trade = Trade(
                    contract_id=sell_order.contract_id,
                    sequence=sell_order.id,
                    fill=len(trades) + 1,
                    buy_order_id=buy_order.id,
                    sell_order_id=sell_order.id,
                    price=best_bid_price,
                    quantity=trade_quantity,
                    generated_at=sell_order.placed_at,
                )
                trades.append(trade)
                resting.append(buy_order)

                fill(sell_order, trade_quantity)
                fill(buy_order, trade_quantity)

                if buy_order.remaining_quantity == 0:
                    del bid_queue[buy_order.id]
                    order_book.orders_by_id.pop(buy_order.id)

            if self_match:
                break

            # If bid queue is empty, remove the price level
            if not bid_queue:
                order_book.bid_queues.pop(best_bid_price)
                order_book.bids.remove(bid_key)

        # Temp
        if trades:
            logger.debug("Matched order with ID {}", sell_order.id)
            logger.debug("Generated {} trades:", len(trades))
            for trade in trades:
                logger.debug(trade)

        return Matched(trades, resting, self_match)
