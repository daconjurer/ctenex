from typing import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ctenex.domain.contracts import ContractCode


class ContractAlreadyOwnedError(Exception):
    """Another process holds the contract, so this one must not serve it."""

    def __init__(self, contract: ContractCode):
        super().__init__(f"contract {contract.value} is owned by another process")
        self.contract = contract


class ContractOwnership:
    """One process owns a contract, enforced by session-level Postgres advisory locks.

    The in-process lock in the dispatcher cannot stop a second worker from building
    its own diverging book. The advisory locks sit on one dedicated connection held
    until `release`, so they also free themselves if the process dies.
    """

    def __init__(self, engine: AsyncEngine):
        self._engine = engine
        self._conn: AsyncConnection | None = None

    async def acquire(self, contracts: Iterable[ContractCode]) -> None:
        """Take every contract's lock, or none: raises if any is already owned."""
        conn = await self._engine.connect()
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        for contract in contracts:
            owned = await conn.scalar(
                text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                {"key": f"ctenex:contract:{contract.value}"},
            )
            if not owned:
                await self._close(conn)
                raise ContractAlreadyOwnedError(contract)
        self._conn = conn

    async def release(self) -> None:
        if self._conn:
            await self._close(self._conn)
            self._conn = None

    @staticmethod
    async def _close(conn: AsyncConnection) -> None:
        # Closing only returns the connection to the pool; its session, and the
        # locks on it, would live on.
        await conn.execute(text("SELECT pg_advisory_unlock_all()"))
        await conn.close()

    # ponytail: no liveness check - if the connection drops, ownership is lost silently;
    # ping it periodically and stop serving when the ping fails.
