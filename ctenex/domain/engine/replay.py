from collections.abc import Iterable

from ctenex.domain.commands import CancelOrder, Cycle, JournaledCommand
from ctenex.domain.engine.matching_engine.model import MatchingEngine
from ctenex.domain.engine.models import Trade
from ctenex.domain.outcomes import OrderNotLive


class ReplayDivergedError(Exception):
    """A journaled cancel found no live order, so the replay is not what was journaled.

    The journal holds only commands the engine carried out, so each of its cancels
    found its order resting when it ran.
    """

    def __init__(self, sequence: int, cancel: CancelOrder):
        super().__init__(
            f"contract {cancel.contract_id}: cycle {sequence} cancelled order "
            f"{cancel.order_id}, which the replay has not resting",
        )


def replay(
    engine: MatchingEngine,
    cycles: Iterable[Cycle[JournaledCommand]],
) -> list[Trade]:
    """Carry out journaled cycles on `engine`, in the order given, and return the trades.

    Each cycle is given its journaled sequence and time, so an engine started empty
    and fed a contract's journal in sequence makes the same trades and leaves the same
    book as the engine that journaled it: the check that the journal is complete and
    that matching is deterministic.
    """
    trades: list[Trade] = []
    for cycle in cycles:
        command = cycle.command
        if isinstance(command, CancelOrder):
            if isinstance(engine.cancel_order(command), OrderNotLive):
                raise ReplayDivergedError(cycle.sequence, command)
        else:
            outcome = engine.place_order(
                command,
                sequence=cycle.sequence,
                placed_at=cycle.at,
            )
            trades.extend(outcome.trades)
    return trades
