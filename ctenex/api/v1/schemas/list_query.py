"""Query parameter models for list endpoints.

An endpoint reads one `ListQuery` subclass with `Query()`, combining the parts it
supports, for example `class OrderListQuery(ListQuery, OrderFilter, SortQuery[...],
PageQuery)`. It is one model because FastAPI hands every query model the whole query
string, so only one model can refuse the parameters it does not know.
"""

from pydantic import BaseModel, ConfigDict, Field

from ctenex.core.data_access.filter_sort import SortOptions, SortOrder, SortParams


class ListQuery(BaseModel):
    """The base of a list endpoint's query: refuses unknown parameters (a 422)."""

    model_config = ConfigDict(extra="forbid")

    def part[M: BaseModel](self, model: type[M]) -> M:
        """The fields of `model` alone, such as the filter, which turns every field
        it holds into a condition."""
        # A model ignores fields it does not declare, so dumping them all would pass
        # today; `include` keeps a model that refuses them working too
        # pragma: no mutate start
        return model.model_validate(self.model_dump(include=set(model.model_fields)))
        # pragma: no mutate end


class SortQuery[S: SortOptions](BaseModel):
    """Sorting by one of the resource's options `S`, ascending unless asked."""

    sort_by: S | None = Field(default=None, description="The key to sort by.")
    sort_order: SortOrder = Field(
        default="asc",
        description="The direction to sort in.",
    )

    def sort_params(self) -> SortParams | None:
        """The sorting the reader applies, or `None` to leave the rows unsorted."""
        if self.sort_by is None:
            return None
        return SortParams(sort_by=self.sort_by.value, sort_order=self.sort_order)


class PageQuery(BaseModel):
    """Which page of the results to return, and its size."""

    limit: int = Field(default=10, ge=1, le=100, description="The page size.")
    page: int = Field(default=1, ge=1, description="The page to return, from 1.")
