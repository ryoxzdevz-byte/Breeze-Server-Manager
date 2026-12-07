"""CraftIP outbound tunnel: connects to a relay and multiplexes local players.

SPDX-License-Identifier: AGPL-3.0-only (interoperable reimplementation).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field

from mcsc_gui.core.craftip.identity import PrivateKey
from mcsc_gui.core.craftip.protocol import (
    PROTOCOL_VERSION,
    TIMEOUT_SEC,
    AuthRequest,
    AuthResponse,
    Data,
    Disconnect,
    HelloResponse,
    Join,
    Ping,
    Pong,
    ProxyError,
    ProxyHello,
    read_packet,
    write_packet,
    write_preface,
)

logger = logging.getLogger(__name__)

MAX_CLIENTS = 255
PING_INTERVAL = 5
RETRY_DELAY = 5
CONNECT_TIMEOUT = 5


@dataclass
class TunnelStatus:
    """Live status shown by the server overview page."""

    state: str = "disabled"  # disabled, connecting, connected, error
    clients: int = 0
    ping_ms: int | None = None
    error: str | None = None
    updated_at: float = field(default_factory=time.time)


class BandwidthLimiter:
    """Simple token scheduler limiting bytes written to the relay."""

    def __init__(self, kbps: int) -> None:
        self.bytes_per_second = kbps * 1024 if kbps > 0 else 0
        self._next = 0.0

    async def take(self, size: int) -> None:
        if not self.bytes_per_second or not size:
            return
        loop = asyncio.get_running_loop()
        now = loop.time()
        start = max(now, self._next)
        if start > now:
            await asyncio.sleep(start - now)
        self._next = start + size / self.bytes_per_second


def _local_host(configured: str | None) -> str:
    """The loopback address of the running Minecraft server.

    A server can bind a specific interface (``server-ip``); connecting to the
    configured address first avoids a false "not reachable" error when
    Windows does not answer on 127.0.0.1.
    """
    host = (configured or "").strip()
    if not host or host in {"0.0.0.0", "::", "*"}:
        return "127.0.0.1"
    if host in {"localhost", "::1"}:
        return "127.0.0.1"
    return host


class TunnelClient:
    """One reconnecting tunnel for one Minecraft server."""

    def __init__(self, server_id: str, relay_host: str, relay_port: int,
                 local_port: int, hostname: str, key: PrivateKey,
                 bandwidth_kbps: int = 0,
                 on_status=None, local_host: str | None = None) -> None:
        self.server_id = server_id
        self.relay_host = relay_host
        self.relay_port = relay_port
        self.local_port = local_port
        self.local_host = _local_host(local_host)
        self.hostname = hostname
        self.key = key
        self.bandwidth = BandwidthLimiter(bandwidth_kbps)
        self.on_status = on_status
        self.status = TunnelStatus()
        self._task: asyncio.Task | None = None
        self._connected_at = time.time()

    def start(self) -> None:
        self.stop()
        self._task = asyncio.create_task(self._run(), name=f"craftip-{self.server_id}")

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
        self._emit(TunnelStatus(state="disabled"))

    async def _run(self) -> None:
        while True:
            self._emit(TunnelStatus(state="connecting"))
            try:
                await self._connect_once()
                error = "relay connection closed"
            except asyncio.CancelledError:
                raise
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("CraftIP tunnel %s: %s", self.server_id, e)
                error = str(e)
            self._emit(TunnelStatus(state="error", error=error))
            await asyncio.sleep(RETRY_DELAY)

    def _emit(self, status: TunnelStatus) -> None:
        self.status = status
        if self.on_status is not None:
            self.on_status(self.server_id, status)

    async def _connect_once(self) -> None:
        local_address = (self.local_host, self.local_port)
        last_error: BaseException | None = None
        # The tunnel starts right after the start command: the Minecraft
        # process may still be opening its port. Retry briefly instead of
        # showing "local server not reachable" while the server is booting.
        for attempt in range(6):
            try:
                _reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(*local_address), CONNECT_TIMEOUT
                )
                writer.close()
                await writer.wait_closed()
                break
            except (OSError, asyncio.TimeoutError) as e:
                last_error = e
                if attempt < 5:
                    await asyncio.sleep(min(1.0 + attempt, 5.0))
        else:
            raise ConnectionError(
                f"Local server not reachable on {local_address[0]}:{local_address[1]}"
            ) from last_error

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.relay_host, self.relay_port), CONNECT_TIMEOUT
            )
        except (OSError, asyncio.TimeoutError) as e:
            raise ConnectionError(f"Relay {self.relay_host}:{self.relay_port} unreachable") from e

        writer.get_extra_info("socket").setblocking(False)
        outgoing: asyncio.Queue = asyncio.Queue()
        clients: dict[int, asyncio.Task] = {}

        writer_task = asyncio.create_task(self._write_loop(writer, outgoing))
        ping_task = asyncio.create_task(self._ping_loop(outgoing))
        try:
            await write_preface(writer)
            await write_packet(writer, ProxyHello(
                version=PROTOCOL_VERSION,
                hostname=self.hostname,
                public_key=self.key.public_key.key,
            ))
            challenge = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
            if not isinstance(challenge, AuthRequest):
                raise ConnectionError(f"Unexpected relay challenge: {challenge!r}")
            await write_packet(writer, AuthResponse(self.key.sign(challenge.challenge)))
            connected = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
            if isinstance(connected, ProxyError):
                raise ConnectionError(f"Relay: {connected.message}")
            if not isinstance(connected, HelloResponse) or connected.version != PROTOCOL_VERSION:
                raise ConnectionError("Incompatible relay version")
            self._emit(TunnelStatus(state="connected"))
            connected_at = self._connected_at = time.time()

            while True:
                packet = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
                if packet is None:
                    raise ConnectionError("Relay closed the connection")
                if isinstance(packet, ProxyError):
                    raise ConnectionError(f"Relay: {packet.message}")
                if isinstance(packet, Pong):
                    elapsed = int((time.time() - connected_at) * 1000) & 0xFFFF
                    ping = (elapsed - packet.value) & 0xFFFF
                    self._emit(TunnelStatus(state="connected", clients=len(clients),
                                            ping_ms=ping))
                elif isinstance(packet, Disconnect):
                    task = clients.pop(packet.client_id, None)
                    if task is not None:
                        task.cancel()
                    self._emit(TunnelStatus(state="connected", clients=len(clients)))
                elif isinstance(packet, Data):
                    task = clients.get(packet.client_id)
                    if task is None or not hasattr(task, "craftip_queue"):
                        await outgoing.put(("disconnect", packet.client_id))
                    else:
                        await task.craftip_queue.put(packet.data)  # type: ignore[attr-defined]
                elif isinstance(packet, Join):
                    client_id = packet.client_id
                    if client_id in clients or client_id >= MAX_CLIENTS:
                        continue
                    to_local: asyncio.Queue = asyncio.Queue()
                    task = asyncio.create_task(
                        self._local_connection(client_id, local_address, to_local, outgoing),
                        name=f"craftip-client-{client_id}",
                    )
                    task.craftip_queue = to_local  # type: ignore[attr-defined]
                    clients[client_id] = task
                    self._emit(TunnelStatus(state="connected", clients=len(clients)))
        finally:
            ping_task.cancel()
            writer_task.cancel()
            for task in clients.values():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.gather(ping_task, writer_task, *clients.values(), return_exceptions=True)
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()
            self._emit(TunnelStatus(state="connecting", clients=0))

    async def _write_loop(self, writer: asyncio.StreamWriter, outgoing: asyncio.Queue) -> None:
        while True:
            kind, first, second = await outgoing.get()
            if kind == "data":
                await self.bandwidth.take(len(second))
                await write_packet(writer, Data(first, second))
            elif kind == "disconnect":
                await write_packet(writer, Disconnect(first))
            elif kind == "ping":
                elapsed = int((time.time() - self._connected_at) * 1000) & 0xFFFF
                await write_packet(writer, Ping(elapsed))

    async def _ping_loop(self, outgoing: asyncio.Queue) -> None:
        while True:
            await asyncio.sleep(PING_INTERVAL)
            await outgoing.put(("ping", 0, None))

    async def _local_connection(self, client_id: int, address: tuple[str, int],
                                to_local: asyncio.Queue, outgoing: asyncio.Queue) -> None:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(*address), CONNECT_TIMEOUT
            )
        except (OSError, asyncio.TimeoutError):
            await outgoing.put(("disconnect", client_id, None))
            return

        async def from_local() -> None:
            while True:
                data = await reader.read(16 * 1024)
                if not data:
                    break
                await outgoing.put(("data", client_id, data))

        read_task = asyncio.create_task(from_local())
        try:
            while True:
                data = await to_local.get()
                writer.write(data)
                await writer.drain()
        finally:
            read_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await read_task
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()
            await outgoing.put(("disconnect", client_id, None))
