"""How rules are checked, for the rule modules of this package.

A rule checks one subject and answers what it finds broken, or `None`. Every rule of
a kind is checked, so the answer is everything the subject breaks, in the rules'
order. A rule that needs more than its subject (a contract's tick size) is built from
it, so it still checks one subject.
"""

from collections.abc import Iterable
from typing import Protocol


class Rule[T](Protocol):
    """A rule `T` meets: what it breaks, or `None`."""

    def __call__(self, subject: T, /) -> str | None: ...


def broken_rules[T](rules: Iterable[Rule[T]], subject: T) -> tuple[str, ...]:
    """What `subject` breaks among `rules`, in their order; empty when it breaks none."""
    return tuple(broken for rule in rules if (broken := rule(subject)) is not None)
