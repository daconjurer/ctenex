from collections.abc import Callable
from typing import Annotated, get_args

from fastapi import Query

from ctenex.core.utils.filter_sort import SortOptions, SortOrder, SortParams


def parse_sorting(options: type[SortOptions]) -> Callable:
    # FastAPI builds the OpenAPI enum from this Literal, which is only known at runtime
    async def _parse_sort(
        sort_by: Annotated[
            options | None,  # pyright: ignore[reportInvalidTypeForm]
            Query(
                examples=None,
                description=f"A key to sort by. Options: {', '.join(options)}",
            ),
        ] = None,
        sort_order: Annotated[
            SortOrder | None,
            Query(description=f"Options: {', '.join(get_args(SortOrder))}"),
        ] = None,
    ):
        if sort_by and sort_order:
            return SortParams(
                sort_by=sort_by,
                sort_order=sort_order,
            )

    return _parse_sort
