import uuid
from typing import Protocol, TypeVar

from pydantic import BaseModel

from ctenex.core.data_access.filter_sort import BaseFilterParams, SortParams
from ctenex.core.db.base import AbstractBase

Entity = TypeVar("Entity", bound=AbstractBase)

# A record's primary key: one value, or a tuple of them in the key's column order
type Key = uuid.UUID | int | str | tuple[uuid.UUID | int | str, ...]


class IRead(Protocol[Entity]):
    """Interface for operations that read from the database."""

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
