from loguru import logger
from sqlalchemy import Select, inspect, select

from ctenex.core.data_access.filter_sort import (
    BaseFilterParams,
    SortParams,
    model_column,
)
from ctenex.core.data_access.interfaces import IRead
from ctenex.core.db.async_session import AsyncSessionStream
from ctenex.core.db.base import AbstractBase
from ctenex.domain.exceptions import CoreException


class GenericReader[Entity: AbstractBase, Key](IRead[Entity, Key]):
    model: type[Entity]

    def __init__(self, db: AsyncSessionStream):
        self.db = db

    def _exclude_deleted(self, statement: Select, include_deleted: bool) -> Select:
        """Hide soft-deleted rows unless the caller opts in (admin use)."""
        if include_deleted:
            return statement
        return statement.where(self.model.is_deleted.is_(False))

    async def get(
        self,
        key: Key,
        include_deleted: bool = False,
    ) -> Entity | None:
        """The record with this primary key: one value, or a tuple in the key's order."""
        logger.info("Getting one {} record by key: {}", self.model.__name__, key)

        values = key if isinstance(key, tuple) else (key,)
        columns = inspect(self.model).primary_key
        statement = select(self.model).where(
            *(c == v for c, v in zip(columns, values, strict=True)),
        )
        statement = self._exclude_deleted(statement, include_deleted)

        async with self.db() as session:
            result = await session.scalar(statement)
            await session.commit()

        return result

    async def get_by(
        self,
        filter: BaseFilterParams,
        include_deleted: bool = False,
    ) -> Entity | None:
        """Read operation.

        Fetches a record by a filter key-value pair.
        """

        logger.info("Getting one {} record by filter {}", self.model.__name__, filter)

        if filter.total_number_of_filters > 1:
            raise CoreException("Only one filter is allowed for this operation.")

        statement = filter.apply_to_statement(select(self.model), self.model)
        statement = self._exclude_deleted(statement, include_deleted)

        async with self.db() as session:
            result = await session.scalar(statement)
            await session.commit()

        return result

    async def get_many(
        self,
        filter: BaseFilterParams | None = None,
        sort: SortParams | None = None,
        limit: int = 10,
        page: int = 1,
        include_deleted: bool = False,
    ) -> list[Entity]:
        """Read operation.

        Fetches a list of records from the database with optional filtering,
         sorting and pagination.
        """

        logger.info("Getting several {} records", self.model.__name__)

        statement = self._exclude_deleted(select(self.model), include_deleted)

        if filter:
            statement = filter.apply_to_statement(statement, self.model)

        # Apply sorting
        if sort:
            by = model_column(self.model, sort.sort_by)
            statement = statement.order_by(
                by.asc() if sort.sort_order == "asc" else by.desc(),
            )

        # Apply pagination
        page = max(page, 1)
        offset = (page - 1) * limit
        statement = statement.offset(offset).limit(limit)

        # Query
        logger.debug(statement.compile(compile_kwargs={"literal_binds": True}))

        async with self.db() as session:
            entities = await session.scalars(statement)
            await session.commit()
            result = list(entities.all())

        return result
