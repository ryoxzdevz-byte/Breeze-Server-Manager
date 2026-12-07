"""Small CraftIP-compatible relay for local testing and self-hosting.

SPDX-License-Identifier: AGPL-3.0-only (interoperable reimplementation).

The relay accepts CraftIP tunnels on one side and Minecraft clients on the
other. Each tunnel registers a hostname; Minecraft handshakes are routed by
the requested host name. This is the same protocol used by public
``*.t.crafty.net`` relays, so a self-hosted relay needs only DNS pointing to
this process.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
from dataclasses import dataclass, field

from mcsc_gui.core.craftip.identity import PublicKey, create_challenge
from mcsc_gui.core.craftip.protocol import (
    MAGIC,
    PROTOCOL_VERSION,
    TIMEOUT_SEC,
    AuthRequest,
    AuthResponse,
    Data,
    Disconnect,
    DisconnectAck,
    HelloResponse,
    Join,
    Ping,
    Pong,
    ProxyError,
    ProxyHello,
    read_packet,
    write_packet,
)

logger = logging.getLogger(__name__)

MAX_CLIENTS = 255


class RelayError(Exception):
    """Relay handshake or protocol error."""


@dataclass
class _Proxy:
    """State of a connected CraftIP tunnel."""

    hostname: str
    writer: asyncio.StreamWriter
    outgoing: asyncio.Queue = field(default_factory=asyncio.Queue)
    clients: list[asyncio.Queue | None] = field(
        default_factory=lambda: [None] * (MAX_CLIENTS + 1)
    )

    def add_client(self, queue: asyncio.Queue) -> int | None:
        for index in range(1, len(self.clients)):
            if self.clients[index] is None:
                self.clients[index] = queue
                return index
        return None

    def remove_client(self, client_id: int) -> None:
        if 0 <= client_id < len(self.clients):
            self.clients[client_id] = None


class RelayServer:
    """Async CraftIP relay. Call :meth:`serve` and await :meth:`wait_closed`."""

    def __init__(self, host: str = "127.0.0.1", port: int = 25576) -> None:
        self.host = host
        self.port = port
        self.proxies: dict[str, _Proxy] = {}
        self._server: asyncio.AbstractServer | None = None
        self._closed = asyncio.Event()

    @property
    def listening(self) -> bool:
        return self._server is not None and self._server.is_serving()

    async def serve(self) -> None:
        self._closed.clear()
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        logger.info("CraftIP relay listening on %s:%s", self.host, self.port)

    async def wait_closed(self) -> None:
        await self._closed.wait()

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self._closed.set()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            prefix = await reader.readexactly(len(MAGIC))
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
            return
        try:
            if prefix == MAGIC:
                await self._handle_proxy(reader, writer)
            else:
                await self._handle_minecraft(reader, writer, prefix)
        except (asyncio.IncompleteReadError, ConnectionError, RelayError, OSError):
            logger.debug("CraftIP relay connection ended", exc_info=True)
        finally:
            with contextlib.suppress(Exception):
                writer.close()

    # --------------------------------------------------------------- tunnel side

    async def _handle_proxy(self, reader: asyncio.StreamReader,
                            writer: asyncio.StreamWriter) -> None:
        version = struct.unpack(">H", await reader.readexactly(2))[0]
        if version != PROTOCOL_VERSION:
            await write_packet(writer, ProxyError(f"Unsupported version: {version}"))
            raise RelayError(f"Unsupported version: {version}")

        hello: ProxyHello | None = None
        while hello is None:
            packet = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
            if isinstance(packet, ProxyHello):
                hello = packet
            elif isinstance(packet, Ping):
                await write_packet(writer, Pong(packet.value))
            else:
                await write_packet(writer, ProxyError("Invalid handshake"))
                raise RelayError("Invalid tunnel handshake")

        public = PublicKey(hello.public_key)
        dot = hello.hostname.find(".")
        suffix = hello.hostname[dot:] if dot >= 0 else ".t.craftip.net"
        if public.hostname(suffix) != hello.hostname:
            await write_packet(writer, ProxyError("Could not authenticate"))
            raise RelayError("Hostname doesn't match the public key")

        challenge = create_challenge()
        await write_packet(writer, AuthRequest(challenge))
        response = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
        if not isinstance(response, AuthResponse) or not public.verify(challenge, response.signature):
            await write_packet(writer, ProxyError("Could not authenticate"))
            raise RelayError("Authentication failed")

        old = self.proxies.get(hello.hostname)
        if old is not None:
            # A stale tunnel (dead PC/network) can leave an orphaned entry; replace it.
            logger.info("Replacing existing CraftIP tunnel for %s", hello.hostname)
            if self.proxies.get(hello.hostname) is old:
                del self.proxies[hello.hostname]
            try:
                old.writer.close()
                await old.writer.wait_closed()
            except Exception:  # pylint: disable=broad-exception-caught
                pass

        proxy = _Proxy(hello.hostname, writer)
        self.proxies[hello.hostname] = proxy
        await write_packet(writer, HelloResponse(PROTOCOL_VERSION))
        try:
            await self._serve_proxy(proxy, reader)
        finally:
            if self.proxies.get(hello.hostname) is proxy:
                del self.proxies[hello.hostname]

    async def _serve_proxy(self, proxy: _Proxy, reader: asyncio.StreamReader) -> None:
        writer_task = asyncio.create_task(self._proxy_writer(proxy))

        async def queue_remove(client_id: int) -> None:
            await proxy.outgoing.put(("remove", client_id, None))

        try:
            while True:
                packet = await asyncio.wait_for(read_packet(reader), TIMEOUT_SEC)
                if packet is None:
                    raise RelayError("Tunnel closed")
                if isinstance(packet, Data):
                    queue = proxy.clients[packet.client_id] if packet.client_id < len(proxy.clients) else None
                    if queue is None:
                        await queue_remove(packet.client_id)
                    else:
                        await queue.put(packet.data)
                elif isinstance(packet, Disconnect):
                    proxy.remove_client(packet.client_id)
                    await proxy.outgoing.put(("ack", packet.client_id, None))
                elif isinstance(packet, Ping):
                    await proxy.outgoing.put(("pong", packet.value, None))
                elif isinstance(packet, ProxyError):
                    raise RelayError(packet.message)
                elif isinstance(packet, DisconnectAck):
                    continue
                else:
                    logger.debug("Unexpected tunnel packet: %r", packet)
        finally:
            writer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await writer_task

    async def _proxy_writer(self, proxy: _Proxy) -> None:
        while True:
            kind, first, second = await proxy.outgoing.get()
            if kind == "add":
                future: asyncio.Future = first
                queue: asyncio.Queue = second
                client_id = proxy.add_client(queue)
                if client_id is None:
                    future.set_result(None)
                    continue
                future.set_result(client_id)
                await write_packet(proxy.writer, Join(client_id))
            elif kind == "packet":
                await write_packet(proxy.writer, Data(first, second))
            elif kind == "remove":
                proxy.remove_client(first)
                await write_packet(proxy.writer, Disconnect(first))
            elif kind == "ack":
                await write_packet(proxy.writer, DisconnectAck(first))
            elif kind == "pong":
                await write_packet(proxy.writer, Pong(first))

    # ------------------------------------------------------------ Minecraft side

    async def _handle_minecraft(self, reader: asyncio.StreamReader,
                                writer: asyncio.StreamWriter, prefix: bytes) -> None:
        hostname, handshake, next_state = await _read_handshake(reader, prefix)
        proxy = self.proxies.get(hostname)
        if proxy is None:
            await _write_offline(writer)
            if next_state == 1:  # status: answer the following ping request too
                await _answer_status_ping(reader, writer)
            return

        reply: asyncio.Future = asyncio.get_running_loop().create_future()
        to_client: asyncio.Queue = asyncio.Queue()
        await proxy.outgoing.put(("add", reply, to_client))
        try:
            client_id = await asyncio.wait_for(reply, 5)
        except asyncio.TimeoutError as e:
            raise RelayError("Client id timeout") from e
        if client_id is None:
            await _write_offline(writer)
            return
        await proxy.outgoing.put(("packet", client_id, handshake))

        async def pump_to_client() -> None:
            while True:
                data = await to_client.get()
                writer.write(data)
                await writer.drain()

        pump = asyncio.create_task(pump_to_client())
        try:
            while True:
                data = await reader.read(16 * 1024)
                if not data:
                    break
                await proxy.outgoing.put(("packet", client_id, data))
        finally:
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pump
            await proxy.outgoing.put(("remove", client_id, None))


class _HandshakeReader:
    """Read a Minecraft handshake from bytes already consumed as a prefix."""

    def __init__(self, reader: asyncio.StreamReader, prefix: bytes) -> None:
        self._reader = reader
        self._buffer = bytearray(prefix)
        self.captured = bytearray(prefix)

    async def _read(self, size: int) -> bytes:
        while len(self._buffer) < size:
            chunk = await self._reader.read(size - len(self._buffer))
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(self._buffer), size)
            self._buffer.extend(chunk)
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        self.captured.extend(data)
        return data

    async def varint(self) -> int:
        value = 0
        for shift in range(0, 35, 7):
            byte = (await self._read(1))[0]
            value |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return value
        raise RelayError("Invalid Minecraft varint")


async def _read_handshake(reader: asyncio.StreamReader,
                          prefix: bytes) -> tuple[str, bytes, int]:
    handshake = _HandshakeReader(reader, prefix)
    await handshake.varint()  # packet length
    if await handshake.varint() != 0:
        raise RelayError("Not a Minecraft handshake")
    await handshake.varint()  # protocol version
    name_length = await handshake.varint()
    name = (await handshake._read(name_length)).decode("utf-8", "replace")  # pylint: disable=protected-access
    await handshake._read(2)  # port  pylint: disable=protected-access
    next_state = await handshake.varint()
    return name, bytes(handshake.captured), next_state


async def _write_packet(writer: asyncio.StreamWriter, packet_id: int, payload: bytes) -> None:
    body = bytearray()
    _write_varint(body, packet_id)
    body.extend(payload)
    frame = bytearray()
    _write_varint(frame, len(body))
    frame.extend(body)
    writer.write(bytes(frame))
    await writer.drain()


async def _write_offline(writer: asyncio.StreamWriter) -> None:
    message = (
        '{"description":{"text":"CraftIP\\nServer not online!"},'
        '"players":{"max":0,"online":0},'
        '"version":{"name":"1.21","protocol":767}}'
    ).encode("utf-8")
    payload = bytearray()
    _write_varint(payload, len(message))
    payload.extend(message)
    await _write_packet(writer, 0, bytes(payload))


async def _answer_status_ping(reader: asyncio.StreamReader,
                              writer: asyncio.StreamWriter) -> None:
    """Reply to the status ping that follows a server-list request."""
    try:
        length = 0
        for shift in range(0, 35, 7):
            byte = (await asyncio.wait_for(reader.readexactly(1), 2))[0]
            length |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
        await asyncio.wait_for(reader.readexactly(length), 2)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, IndexError):
        return
    await _write_packet(writer, 1, b"\x00\x00\x00\x00\x00\x00\x00\x00")


def _write_varint(out: bytearray, value: int) -> None:
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return
