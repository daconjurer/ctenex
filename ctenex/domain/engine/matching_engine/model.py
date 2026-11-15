import threading
from collections.abc import Callable, Iterable
from functools import wraps
from typing import Concatenate, NamedTuple
from uuid import UUID

from loguru import logger

from ctenex.domain.commands import CancelOrder
from ctenex.domain.engine.models import ContractId, Order, Trade
from ctenex.domain.engine.order_book.model import OrderBook
from ctenex.domain.enums import (
    CancelReason,
    OpenOrderStatus,
    OrderSide,
    OrderType,
    ProcessedOrderStatus,
)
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
    resting: list[Order]  # resting orders the walk changed
    self_matched: bool  # the walk stopped at the incoming order's own trader


class MatchingEngine:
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
    def add_order(self, order: Order) -> PlaceOrderOutcome:
        """Add an order to the book and return the order plus any trades.

        The engine keeps no trade: they leave in the result, for the journal to store.
        """
        logger.debug("Adding order: {}", order)

        if order.remaining_quantity is None:
            order.remaining_quantity = order.quantity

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
        assert order.remaining_quantity is not None
        if order.remaining_quantity == 0:
            return
        if self_matched or order.type == OrderType.MARKET:
            order.status = ProcessedOrderStatus.CANCELLED
            order.cancel_reason = (
                CancelReason.SELF_TRADE
                if self_matched
                else CancelReason.MARKET_REMAINDER
            )
        else:
            self.order_books[order.contract_id].add_order(order)

    @_single_thread
    def get_orders(self, contract_id: ContractId) -> list[Order]:
        return self.order_books[contract_id].get_orders()

    @_single_thread
    def get_order(self, order_id: UUID) -> Order | None:
        """Find a resting order. Filled and cancelled orders are not kept."""
        for book in self.order_books.values():
            if order_id in book.orders_by_id:
                return book.orders_by_id[order_id]
        return None

    @_single_thread
    def cancel_order(
        self,
        command: CancelOrder,
    ) -> Result[CancelOrderOutcome, OrderNotLive]:
        """Cancel a resting order, or refuse: it is not in any book."""
        for book in self.order_books.values():
            if (order := book.cancel_order(command.order_id)) is not None:
                return CancelOrderOutcome(order=order)
        return OrderNotLive(order_id=command.order_id)

    def _match_buy_order(self, buy_order: Order) -> Matched:
        trades: list[Trade] = []
        resting: list[Order] = []
        # pragma: no mutate start
        self_match = False  # None is as falsy
        # pragma: no mutate end
        order_book = self.order_books[buy_order.contract_id]

        # Best (lowest) ask price first; filled levels leave the book as the walk goes
        while buy_order.remaining_quantity and order_book.asks:
            best_ask_price = order_book.asks[0]

            # For limit orders, check if the price is acceptable
            if buy_order.type == OrderType.LIMIT:
                assert buy_order.price is not None  # domain/rules.py
                if best_ask_price > buy_order.price:
                    break

            # Match against the asks at this price, first in time first
            ask_queue = order_book.ask_queues[best_ask_price]
            while buy_order.remaining_quantity and ask_queue:
                sell_order = next(iter(ask_queue.values()))
                assert sell_order.remaining_quantity is not None  # set when it rested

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
                    buy_order_id=buy_order.id,
                    sell_order_id=sell_order.id,
                    price=best_ask_price,
                    quantity=trade_quantity,
                )
                trades.append(trade)
                resting.append(sell_order)

                # Update order quantities
                buy_order.remaining_quantity -= trade_quantity
                sell_order.remaining_quantity -= trade_quantity

                # Update order statuses
                if sell_order.remaining_quantity == 0:
                    sell_order.status = ProcessedOrderStatus.FILLED
                    del ask_queue[sell_order.id]
                    order_book.orders_by_id.pop(sell_order.id)
                else:
                    sell_order.status = OpenOrderStatus.PARTIALLY_FILLED

                if buy_order.remaining_quantity == 0:
                    buy_order.status = ProcessedOrderStatus.FILLED
                else:
                    buy_order.status = OpenOrderStatus.PARTIALLY_FILLED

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
        resting: list[Order] = []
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
            if sell_order.type == OrderType.LIMIT:
                assert sell_order.price is not None  # domain/rules.py
                if best_bid_price < sell_order.price:
                    break

            # Match against the bids at this price, first in time first
            bid_queue = order_book.bid_queues[best_bid_price]
            while sell_order.remaining_quantity and bid_queue:
                buy_order = next(iter(bid_queue.values()))
                assert buy_order.remaining_quantity is not None  # set when it rested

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
                    buy_order_id=buy_order.id,
                    sell_order_id=sell_order.id,
                    price=best_bid_price,
                    quantity=trade_quantity,
                )
                trades.append(trade)
                resting.append(buy_order)

                # Update order quantities
                sell_order.remaining_quantity -= trade_quantity
                buy_order.remaining_quantity -= trade_quantity

                # Update order statuses
                if buy_order.remaining_quantity == 0:
                    buy_order.status = ProcessedOrderStatus.FILLED
                    del bid_queue[buy_order.id]
                    order_book.orders_by_id.pop(buy_order.id)
                else:
                    buy_order.status = OpenOrderStatus.PARTIALLY_FILLED

                if sell_order.remaining_quantity == 0:
                    sell_order.status = ProcessedOrderStatus.FILLED
                else:
                    sell_order.status = OpenOrderStatus.PARTIALLY_FILLED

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
