import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress


class StallingProxy:
    """A TCP proxy to Postgres that can stall traffic without losing any of it.

    A stall holds the bytes until `resume`, as TCP does while a network path is down
    and retransmits after: the connections stay open and nothing is dropped.
    """

    def __init__(self, host: str, port: int):
        self._upstream = (host, port)
        self._flowing = asyncio.Event()
        self._flowing.set()
        self.port = 0

    def stall(self) -> None:
        self._flowing.clear()

    def resume(self) -> None:
        self._flowing.set()

    @asynccontextmanager
    async def running(self) -> AsyncIterator["StallingProxy"]:
        pumps: set[asyncio.Task] = set()

        async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            try:
                with suppress(ConnectionError):
                    while data := await reader.read(65536):
                        await self._flowing.wait()
                        writer.write(data)
                        await writer.drain()
            finally:
                writer.close()

        async def connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            up_reader, up_writer = await asyncio.open_connection(*self._upstream)
            for task in (pump(reader, up_writer), pump(up_reader, writer)):
                pumps.add(asyncio.create_task(task))

        server = await asyncio.start_server(connect, "127.0.0.1", 0)
        self.port = server.sockets[0].getsockname()[1]
        try:
            yield self
        finally:
            self.resume()
            server.close()
            for task in pumps:
                task.cancel()
            await asyncio.gather(*pumps, return_exceptions=True)
            await server.wait_closed()
