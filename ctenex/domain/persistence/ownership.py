from contextlib import asynccontextmanager
from typing import AsyncGenerator, Iterable

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

from ctenex.domain.engine.models import ContractId

APPLICATION_NAME = "ctenex:ownership"


class ContractAlreadyOwnedError(Exception):
    """Another process holds the contract, so this one must not serve it."""

    def __init__(self, contract: ContractId):
        super().__init__(f"contract {contract} is owned by another process")
        self.contract = contract


class ContractOwnership:
    """One process owns a contract, enforced by session-level Postgres advisory locks.

    The in-process lock in the dispatcher cannot stop a second worker from building
    its own diverging book. Each contract's lock sits on its own connection, held until
    `release`, so it also frees itself if the process dies.

    The contract's journal is written on that same connection (`sessions`), so a write
    can only commit while the session, and the lock on it, is alive: once the session
    ends, another process may take the contract, and every later write fails instead
    of landing beside the new owner's. A session that ends is also noticed at once, so
    `held` turns false for good and the dispatcher refuses the contract's writes before
    matching them.
    """

    def __init__(self, engine: AsyncEngine):
        self._engine = engine
        self._conns: dict[ContractId, AsyncConnection] = {}
        self._sessions: dict[ContractId, async_sessionmaker[AsyncSession]] = {}
        self._lost: set[ContractId] = set()

    def held(self, contract: ContractId) -> bool:
        """Whether the contract's lock is still held: false once its session is lost."""
        return contract in self._conns and contract not in self._lost

    def sessions(self, contract: ContractId) -> async_sessionmaker[AsyncSession]:
        """Sessions on the connection holding the contract's lock, for its journal."""
        return self._sessions[contract]

    async def acquire(self, contracts: Iterable[ContractId]) -> None:
        """Take every contract's lock, or none: raises if any is already owned."""
        try:
            for contract in contracts:
                await self._take(contract)
        except BaseException:
            await self.release()
            raise

    @asynccontextmanager
    async def owning(
        self,
        contracts: Iterable[ContractId],
    ) -> AsyncGenerator[None, None]:
        """Hold every contract's lock for the `async with` body, released on any exit."""
        await self.acquire(contracts)
        try:
            yield
        finally:
            await self.release()

    async def release(self) -> None:
        conns, self._conns, self._sessions = self._conns, {}, {}
        for conn in conns.values():
            # Ending the session is what frees its lock: a pooled connection would
            # outlive the close with the lock still on it
            await conn.invalidate()
            await conn.close()
        self._lost.clear()

    async def _take(self, contract: ContractId) -> None:
        conn = await self._engine.connect()
        self._conns[contract] = conn
        # Named so operators (and the failure drills) can find it in pg_stat_activity
        await conn.execute(text(f"SET application_name = '{APPLICATION_NAME}'"))
        owned = await conn.scalar(
            # SQL keywords are case-blind
            text("SELECT pg_try_advisory_lock(hashtext(:key))"),  # pragma: no mutate
            {"key": f"ctenex:contract:{contract}"},
        )
        # The lock is session-level, so it outlives this transaction
        await conn.commit()
        if not owned:
            raise ContractAlreadyOwnedError(contract)
        driver_conn = (await conn.get_raw_connection()).driver_connection
        assert driver_conn is not None  # a checked-out connection has one
        driver_conn.add_termination_listener(lambda _: self._lose(contract, conn))
        # Equivalent today, since no write reads a row back after its commit; it keeps
        # one that does from lazy loading, which fails under asyncio
        # pragma: no mutate start
        self._sessions[contract] = async_sessionmaker(
            bind=conn,
            expire_on_commit=False,
        )
        # pragma: no mutate end

    def _lose(self, contract: ContractId, conn: AsyncConnection) -> None:
        # A released contract's session ends too, but that is not a loss
        if self._conns.get(contract) is conn and contract not in self._lost:
            self._lost.add(contract)
            logger.critical(
                f"Ownership of {contract} lost (its session ended): its writes are refused",
            )
