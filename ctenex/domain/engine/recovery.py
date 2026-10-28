from typing import Iterable

from ctenex.domain.contracts import ContractCode
from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.models import Order
from ctenex.domain.engine.order_book.model import OrderBook


class CrossedBookError(Exception):
    """A rebuilt book has a bid at or above an ask, which the engine never leaves.

    Cancel-newest self-trade prevention never lets an order rest against its own
    trader's opposite order, so a crossed book in Postgres means corrupt data.
    """

    def __init__(self, contract: ContractCode, bid: Order, ask: Order):
        super().__init__(
            f"contract {contract.value} rebuilt crossed: bid {bid.id} at {bid.price} "
            f">= ask {ask.id} at {ask.price}"
        )
        self.contract = contract


def rebuild(dispatcher: Dispatcher, orders: Iterable[Order]) -> None:
    """Load the live orders from Postgres into the books in time priority, without matching.

    Matching them again would trade resting quantity that already traded. Each
    contract's stamping continues after its newest loaded `placed_at`, so new orders
    queue behind the rebuilt ones whatever the wall clock says.
    """
    books = dispatcher.engine.order_books
    # Stamps are unique per contract since the dispatcher took them over; the id only
    # makes older ties replay the same way every time
    for order in sorted(orders, key=lambda o: (o.placed_at, o.id)):
        books[order.contract_id].add_order(order)
        dispatcher.continue_after(order.contract_id, order.placed_at)
    for book in books.values():
        _refuse_if_crossed(book)


def _refuse_if_crossed(book: OrderBook) -> None:
    if not book.bids or not book.asks:
        return
    best_bid, best_ask = -book.bids.keys()[0], book.asks.keys()[0]
    if best_bid >= best_ask:
        raise CrossedBookError(
            ContractCode(book.contract_id),
            book.bid_queues[best_bid][0],
            book.ask_queues[best_ask][0],
        )
