from collections.abc import AsyncIterable, Mapping

from ctenex.domain.engine.dispatcher import Dispatcher
from ctenex.domain.engine.models import ContractId, LimitOrder
from ctenex.domain.engine.order_book.model import OrderBook


class CrossedBookError(Exception):
    """A rebuilt book has a bid at or above an ask, which the engine never leaves.

    Cancel-newest self-trade prevention never lets an order rest against its own
    trader's opposite order, so a crossed book in Postgres means corrupt data.
    """

    def __init__(self, contract: ContractId, bid: LimitOrder, ask: LimitOrder):
        super().__init__(
            f"contract {contract} rebuilt crossed: bid {bid.id} at {bid.price} "
            f">= ask {ask.id} at {ask.price}",
        )


class UnorderedRebuildError(Exception):
    """The live orders did not arrive in time priority, so the queues would be wrong."""

    def __init__(self, order: LimitOrder, previous: LimitOrder):
        super().__init__(
            f"contract {order.contract_id}: order {order.id} placed at "
            f"{order.placed_at} arrived after order {previous.id} placed at "
            f"{previous.placed_at}",
        )


async def rebuild(
    dispatcher: Dispatcher,
    orders: AsyncIterable[LimitOrder],
    last_sequences: Mapping[ContractId, int],
) -> None:
    """Load the live orders from Postgres into the books, without matching.

    Matching them again would trade resting quantity that already traded. The orders
    are streamed, so they must arrive in time priority, (`placed_at`, `id`) ascending;
    the rebuild fails if they do not, rather than queue them wrongly. Each contract's
    stamping continues after its newest loaded `placed_at`, so new orders queue behind
    the rebuilt ones whatever the wall clock says.

    `last_sequences` is each contract's highest stored order id, over every order and
    not only the live ones, so the next cycle is numbered after it and no id repeats:
    the highest may belong to a filled or cancelled order.
    """
    books = dispatcher.engine.order_books
    previous: dict[ContractId, LimitOrder] = {}
    async for order in orders:
        last = previous.get(order.contract_id)
        # Stamps are unique per contract since the dispatcher took them over; the id
        # only orders older ties the same way every time. Ids are unique, so `<` and
        # `<=` cannot differ here.
        # pragma: no mutate start
        if last and (order.placed_at, order.id) < (last.placed_at, last.id):
            # pragma: no mutate end
            raise UnorderedRebuildError(order, last)
        books[order.contract_id].add_order(order)
        dispatcher.continue_after(order.contract_id, order.placed_at)
        previous[order.contract_id] = order
    for contract, last in last_sequences.items():
        dispatcher.continue_sequence(contract, last)
    for book in books.values():
        _refuse_if_crossed(book)


def _refuse_if_crossed(book: OrderBook) -> None:
    if not book.bids or not book.asks:
        return
    best_bid, best_ask = -book.bids[0], book.asks[0]
    if best_bid >= best_ask:
        raise CrossedBookError(
            book.contract_id,
            next(iter(book.bid_queues[best_bid].values())),
            next(iter(book.ask_queues[best_ask].values())),
        )
