from typing import Protocol

from pydantic import BaseModel

from ctenex.core.data_access.filter_sort import BaseFilterParams, SortParams
from ctenex.core.db.base import AbstractBase


class IRead[Entity: AbstractBase, Key: tuple[object, ...]](Protocol):
    """Interface for operations that read from the database.

    `Key` is the entity's primary key: a tuple of its columns' values, in the key's
    column order, with one value for a single-column key.
    """

    async def get(
        self,
        key: Key,
        include_deleted: bool = False,
    ) -> Entity | None:
        """Get an entity by its primary key."""
        ...

    async def get_by(
        self,
        filter: BaseFilterParams,
        include_deleted: bool = False,
    ) -> Entity | None:
        """Get an entity using a key-value filter."""
        ...

    async def get_many(
        self,
        filter: BaseFilterParams | None = None,
        sort: SortParams | None = None,
        limit: int = 10,
        page: int = 1,
        include_deleted: bool = False,
    ) -> list[Entity]:
        """Get multiple entities using a filter, sort, limit, and page."""
        ...


class Schema(BaseModel): ...
