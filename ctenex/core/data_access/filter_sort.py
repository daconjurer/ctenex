import operator
from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, column

from ctenex.core.db.base import AbstractBase
from ctenex.core.db.utils import get_entity_fields

# Filtering

# Timestamp-related filtering constants
TIMESTAMP_FIELD_SUFFIX = "_at"
TIMESTAMP_AT_OR_AFTER_FILTER_SUFFIX = "_at_or_after"
TIMESTAMP_BEFORE_FILTER_SUFFIX = "_before"


FilterType = str | int | bool | datetime | UUID


class BaseFilterParams(BaseModel):
    """
    Base class for filter parameters (this is the parameters container to be
    used in the query).

    When subclassing, define the filter parameters as fields. A field matches the
    column of the same name, except for timestamp bounds: `<name>_at_or_after` and
    `<name>_before` bound the `<name>_at` column (inclusive and exclusive).

    Example for a model with a `placed_at` field:
    ```
    class OrderFilterParams(BaseFilterParams):
        contract_id: str | None = None
        placed_at_or_after: datetime | None = None
        placed_before: datetime | None = None
    ```
    """

    @property
    def total_number_of_filters(self) -> int:
        """How many fields are set, each one a condition."""
        return len(self._get_filters())

    def _get_filters(self) -> dict[str, FilterType]:
        """The set fields by name, enums as their stored value."""
        # Enum filters are compared against the stored (string) value. Converted here
        # rather than with `use_enum_values`, which would hand every model inheriting
        # the filter (a list endpoint's query) strings where it declares enums.
        return {
            name: value.value if isinstance(value, Enum) else value
            for name, value in self
            if value is not None
        }

    def apply_to_statement(
        self,
        statement: Select,
        model: type[AbstractBase],
    ) -> Select:
        """`statement` narrowed to the rows of `model` matching every set field.

        Raises `ValueError` for a timestamp bound on a column `model` lacks.
        """
        columns = get_entity_fields(model)
        for key, value in self._get_filters().items():
            statement = statement.where(_condition(key, value, columns))
        return statement


# A `<name>_at_or_after` or `<name>_before` filter bounds the `<name>_at` column
_TIMESTAMP_BOUNDS = (
    (TIMESTAMP_AT_OR_AFTER_FILTER_SUFFIX, operator.ge),
    (TIMESTAMP_BEFORE_FILTER_SUFFIX, operator.lt),
)


def _condition(key: str, value: FilterType, columns: list[str]) -> ColumnElement:
    """The condition filter `key` sets: a bound on a timestamp column for
    `<name>_at_or_after` (inclusive) and `<name>_before` (exclusive), and equality
    with the column of the same name otherwise."""
    for suffix, compare in _TIMESTAMP_BOUNDS:
        if key.endswith(suffix):
            name = key.removesuffix(suffix) + TIMESTAMP_FIELD_SUFFIX
            if name not in columns:
                # A filter class declaring a bound on a column the table lacks
                raise ValueError(f"Invalid timestamp filter: {key}")
            return compare(column(name), value)
    return column(key) == value


# Sorting

SortOrder = Literal["asc", "desc"]


class SortParams(BaseModel):
    """
    Container class for the sorting parameters. To be populated with the
    `sort_by` and `sort_order` queries.
    """

    sort_by: str
    sort_order: SortOrder


class SortOptions(str, Enum):
    """When subclassing, define the available sorting options."""
