import asyncio
from contextlib import asynccontextmanager, suppress
from typing import AsyncGenerator, Iterable

import asyncpg
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ctenex.domain.engine.models import ContractId

APPLICATION_NAME = "ctenex:ownership"
# How often the ownership connection is pinged, and how long a ping may take
PING_INTERVAL = 1.0


class ContractAlreadyOwnedError(Exception):
    """Another process holds the contract, so this one must not serve it."""

    def __init__(self, contract: ContractId):
        super().__init__(f"contract {contract} is owned by another process")
        self.contract = contract


class ContractOwnership:
    """One process owns a contract, enforced by session-level Postgres advisory locks.

    The in-process lock in the dispatcher cannot stop a second worker from building
    its own diverging book. The advisory locks sit on one dedicated connection held
    until `release`, so they also free themselves if the process dies.

    If that connection's session ends (a killed backend, a database restart), the locks
    go with it and another process can take the contracts, so `held` turns false for
    good and the dispatcher refuses writes. A session that ends is noticed at once; a
    connection that goes silent (a network cut) is noticed by a failed ping.
    """

    def __init__(self, engine: AsyncEngine, ping_interval: float = PING_INTERVAL):
        self._engine = engine
        self._ping_interval = ping_interval
        self._conn: AsyncConnection | None = None
        self._driver_conn: asyncpg.Connection | None = None
        self._pinging: asyncio.Task | None = None
        self._lost = False

    def held(self) -> bool:
        """Whether the locks are still held: false once the session is lost."""
        return self._conn is not None and not self._lost

    async def acquire(self, contracts: Iterable[ContractId]) -> None:
        """Take every contract's lock, or none: raises if any is already owned."""
        conn = await self._engine.connect()
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        # Named so operators (and the failure drills) can find it in pg_stat_activity
        await conn.execute(text(f"SET application_name = '{APPLICATION_NAME}'"))
        for contract in contracts:
            owned = await conn.scalar(
                text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                {"key": f"ctenex:contract:{contract}"},
            )
            if not owned:
                await self._close(conn)
                raise ContractAlreadyOwnedError(contract)
        self._conn, self._lost = conn, False
        driver_conn = (await conn.get_raw_connection()).driver_connection
        assert driver_conn is not None  # a checked-out connection has one
        driver_conn.add_termination_listener(self._on_terminated)
        self._driver_conn = driver_conn
        self._pinging = asyncio.create_task(self._ping(conn))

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
        if self._pinging:
            self._pinging.cancel()
            with suppress(asyncio.CancelledError):
                await self._pinging
            self._pinging = None
        if self._conn:
            if self._driver_conn:
                # Closing it below is not a loss
                self._driver_conn.remove_termination_listener(self._on_terminated)
            await self._close(self._conn)
            self._conn = self._driver_conn = None

    def _on_terminated(self, _driver_conn) -> None:
        self._lose("its session ended")

    async def _ping(self, conn: AsyncConnection) -> None:
        while True:
            await asyncio.sleep(self._ping_interval)
            try:
                await asyncio.wait_for(
                    conn.execute(text("SELECT 1")),
                    self._ping_interval,
                )
            except Exception:
                self._lose("the ping failed")
                return

    def _lose(self, why: str) -> None:
        if not self._lost:
            self._lost = True
            logger.critical(f"Contract ownership lost ({why}): writes are refused")

    @staticmethod
    async def _close(conn: AsyncConnection) -> None:
        # Closing only returns the connection to the pool; its session, and the
        # locks on it, would live on.
        try:
            await conn.execute(text("SELECT pg_advisory_unlock_all()"))
            await conn.execute(text("RESET application_name"))
        except Exception:
            # The session is gone or unusable (a database restart, a killed backend).
            # Discard the connection instead of pooling it: ending the session is what
            # frees any locks it still holds.
            logger.warning("Could not unlock the contracts; discarding the connection")
            await conn.invalidate()
        await conn.close()
