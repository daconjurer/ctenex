import uuid
from typing import Type

from loguru import logger
from sqlalchemy import Select, column, select

from ctenex.core.data_access.interfaces import Entity, IRead
from ctenex.core.db.async_session import AsyncSessionStream
from ctenex.core.utils.filter_sort import BaseFilterParams, SortParams
from ctenex.domain.exceptions import CoreException


class GenericReader(IRead[Entity]):
    model: Type[Entity]

    def _exclude_deleted(self, statement: Select, include_deleted: bool) -> Select:
        """Hide soft-deleted rows unless the caller opts in (admin use)."""
        if include_deleted:
            return statement
        return statement.where(self.model.is_deleted.is_(False))

    async def get(
        self,
        db: AsyncSessionStream,
        id: uuid.UUID,
        include_deleted: bool = False,
    ) -> Entity | None:
        logger.info(f"Getting one {self.model.__name__} record by ID: {id}")

        statement = select(self.model).where(column("id") == id)
        statement = self._exclude_deleted(statement, include_deleted)

        async with db() as session:
            result = await session.scalar(statement)
            await session.commit()

        return result

    async def get_by(
        self,
        db: AsyncSessionStream,
        filter: BaseFilterParams,
        include_deleted: bool = False,
    ) -> Entity | None:
        """Read operation.

        Fetches a record by a filter key-value pair.
        """

        logger.info(f"Getting one {self.model.__name__} record by filter {filter}")

        if filter.total_number_of_filters > 1:
            raise CoreException("Only one filter is allowed for this operation.")

        statement = filter.apply_to_statement(select(self.model), self.model)
        statement = self._exclude_deleted(statement, include_deleted)

        async with db() as session:
            result = await session.scalar(statement)
            await session.commit()

        return result

    async def get_many(
        self,
        db: AsyncSessionStream,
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

        logger.info(f"Getting several {self.model.__name__} records")

        statement = self._exclude_deleted(select(self.model), include_deleted)

        if filter:
            statement = filter.apply_to_statement(statement, self.model)

        # Apply sorting
        if sort:
            statement = statement.order_by(
                column(sort.sort_by).asc()
                if sort.sort_order == "asc"
                else column(sort.sort_by).desc()
            )

        # Apply pagination
        page = 1 if page < 1 else page
        offset = (page - 1) * limit
        statement = statement.offset(offset).limit(limit)

        # Query
        logger.debug(statement.compile(compile_kwargs={"literal_binds": True}))

        async with db() as session:
            entities = await session.scalars(statement)
            await session.commit()
            result = list(entities.all())

        return result
