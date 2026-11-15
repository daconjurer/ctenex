import uuid
from typing import Protocol, TypeVar

from pydantic import BaseModel

from ctenex.core.data_access.filter_sort import BaseFilterParams, SortParams
from ctenex.core.db.base import AbstractBase

Entity = TypeVar("Entity", bound=AbstractBase)


class IRead(Protocol[Entity]):
    """Interface for operations that read from the database."""

    async def get(
        self,
        id: uuid.UUID,
        include_deleted: bool = False,
    ) -> Entity | None:
        """Get an entity by its ID."""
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
