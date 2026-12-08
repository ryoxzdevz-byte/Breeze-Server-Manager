"""CraftIP v1 wire protocol (bincode v1 control frames + raw data frames).

SPDX-License-Identifier: AGPL-3.0-only (interoperable reimplementation).

Control frames are ``u16 BE length`` followed by a little-endian bincode v1
payload. Enum variants are encoded as a ``u32`` discriminant, strings as
``u64 LE length + UTF-8`` and ``usize`` as ``u64 LE``. Data frames use the high
bit of the length header and carry a ``u16 BE`` client id followed by raw
Minecraft bytes.
"""

from __future__ import annotations

import asyncio
import struct
from dataclasses import dataclass, field

MAGIC = b"CraftIP"
PROTOCOL_VERSION = 1
MAX_PACKET_SIZE = 64 * 1024
TIMEOUT_SEC = 20
DATA_FLAG = 0x8000

_VARIANT_HELLO = 0
_VARIANT_AUTH_REQUEST = 1
_VARIANT_AUTH_RESPONSE = 2
_VARIANT_HELLO_RESPONSE = 3
_VARIANT_JOIN = 4
_VARIANT_DISCONNECT = 5
_VARIANT_DISCONNECT_ACK = 6
_VARIANT_ERROR = 7
_VARIANT_DATA = 8
_VARIANT_PING = 9
_VARIANT_PONG = 10


class PacketError(Exception):
    """Invalid or oversized CraftIP frame."""


@dataclass(frozen=True)
class ProxyHello:
    version: int = PROTOCOL_VERSION
    hostname: str = ""
    public_key: bytes = b""
    variant: int = field(default=_VARIANT_HELLO, init=False)


@dataclass(frozen=True)
class AuthRequest:
    challenge: bytes = b""
    variant: int = field(default=_VARIANT_AUTH_REQUEST, init=False)


@dataclass(frozen=True)
class AuthResponse:
    signature: bytes = b""
    variant: int = field(default=_VARIANT_AUTH_RESPONSE, init=False)


@dataclass(frozen=True)
class HelloResponse:
    version: int = PROTOCOL_VERSION
    variant: int = field(default=_VARIANT_HELLO_RESPONSE, init=False)


@dataclass(frozen=True)
class Join:
    client_id: int = 0
    variant: int = field(default=_VARIANT_JOIN, init=False)


@dataclass(frozen=True)
class Disconnect:
    client_id: int = 0
    variant: int = field(default=_VARIANT_DISCONNECT, init=False)


@dataclass(frozen=True)
class DisconnectAck:
    client_id: int = 0
    variant: int = field(default=_VARIANT_DISCONNECT_ACK, init=False)


@dataclass(frozen=True)
class ProxyError:
    message: str = ""
    variant: int = field(default=_VARIANT_ERROR, init=False)


@dataclass(frozen=True)
class Data:
    client_id: int = 0
    data: bytes = b""
    variant: int = field(default=_VARIANT_DATA, init=False)


@dataclass(frozen=True)
class Ping:
    value: int = 0
    variant: int = field(default=_VARIANT_PING, init=False)


@dataclass(frozen=True)
class Pong:
    value: int = 0
    variant: int = field(default=_VARIANT_PONG, init=False)


@dataclass(frozen=True)
class Unknown:
    """Unknown control variant, kept so a peer never breaks the reader."""

    variant: int = -1


Packet = (
    ProxyHello | AuthRequest | AuthResponse | HelloResponse | Join | Disconnect
    | DisconnectAck | ProxyError | Data | Ping | Pong | Unknown
)


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _u64(value: int) -> bytes:
    return struct.pack("<Q", value)


def _u16le(value: int) -> bytes:
    return struct.pack("<H", value)


def _string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return _u64(len(encoded)) + encoded


def _read_string(payload: bytes, offset: int) -> tuple[str, int]:
    if offset + 8 > len(payload):
        raise PacketError("Truncated string length")
    length = struct.unpack_from("<Q", payload, offset)[0]
    offset += 8
    if length > len(payload) - offset:
        raise PacketError("Truncated string")
    return payload[offset:offset + length].decode("utf-8"), offset + length


def encode_control(packet: Packet) -> bytes:
    """Encode a control packet into a framed payload (no length prefix)."""
    if isinstance(packet, ProxyHello):
        payload = (
            _u32(_VARIANT_HELLO) + _u16le(packet.version) + _string(packet.hostname)
            + _u32(0) + packet.public_key  # ProxyAuthenticator::PublicKey
        )
    elif isinstance(packet, AuthRequest):
        payload = _u32(_VARIANT_AUTH_REQUEST) + packet.challenge
    elif isinstance(packet, AuthResponse):
        payload = _u32(_VARIANT_AUTH_RESPONSE) + packet.signature
    elif isinstance(packet, HelloResponse):
        payload = _u32(_VARIANT_HELLO_RESPONSE) + _u16le(packet.version)
    elif isinstance(packet, Join):
        payload = _u32(_VARIANT_JOIN) + _u64(packet.client_id)
    elif isinstance(packet, Disconnect):
        payload = _u32(_VARIANT_DISCONNECT) + _u64(packet.client_id)
    elif isinstance(packet, DisconnectAck):
        payload = _u32(_VARIANT_DISCONNECT_ACK) + _u64(packet.client_id)
    elif isinstance(packet, ProxyError):
        payload = _u32(_VARIANT_ERROR) + _string(packet.message)
    elif isinstance(packet, Ping):
        payload = _u32(_VARIANT_PING) + _u16le(packet.value)
    elif isinstance(packet, Pong):
        payload = _u32(_VARIANT_PONG) + _u16le(packet.value)
    else:
        raise PacketError(f"Can't encode {packet!r} as a control packet")
    if len(payload) > MAX_PACKET_SIZE or len(payload) > 0xFFFF:
        raise PacketError("Packet too long")
    return payload


def encode_data(client_id: int, data: bytes) -> bytes:
    """Encode a raw Minecraft data frame (without the length header)."""
    if client_id < 0 or client_id > 0xFFFF:
        raise PacketError("Invalid client id")
    return struct.pack(">H", client_id) + data


def encode_packet(packet: Packet) -> bytes:
    """Frame a packet for the wire (length header included)."""
    if isinstance(packet, Data):
        payload = encode_data(packet.client_id, packet.data)
        return struct.pack(">H", len(payload) | DATA_FLAG) + payload
    payload = encode_control(packet)
    return struct.pack(">H", len(payload)) + payload


def decode_packet(buffer: bytearray) -> Packet | None:
    """Decode one complete packet from ``buffer``, consuming its bytes.

    Returns ``None`` when more bytes are needed.
    """
    if len(buffer) < 2:
        return None
    start = struct.unpack_from(">H", buffer)[0]
    length = start & ~DATA_FLAG
    if length > MAX_PACKET_SIZE:
        raise PacketError("Packet too long")
    if len(buffer) < length + 2:
        return None
    payload = bytes(buffer[2:2 + length])
    del buffer[:length + 2]

    if start & DATA_FLAG:
        if len(payload) < 2:
            raise PacketError("Truncated data packet")
        return Data(struct.unpack_from(">H", payload)[0], payload[2:])

    if len(payload) < 4:
        raise PacketError("Truncated control packet")
    variant = struct.unpack_from("<I", payload)[0]
    try:
        if variant == _VARIANT_HELLO:
            version = struct.unpack_from("<H", payload, 4)[0]
            hostname, offset = _read_string(payload, 6)
            if offset + 36 > len(payload):
                raise PacketError("Truncated hello packet")
            return ProxyHello(version, hostname, payload[offset + 4:offset + 36])
        if variant == _VARIANT_AUTH_REQUEST:
            return AuthRequest(payload[4:68])
        if variant == _VARIANT_AUTH_RESPONSE:
            return AuthResponse(payload[4:68])
        if variant == _VARIANT_HELLO_RESPONSE:
            return HelloResponse(struct.unpack_from("<H", payload, 4)[0])
        if variant in (_VARIANT_JOIN, _VARIANT_DISCONNECT, _VARIANT_DISCONNECT_ACK):
            client_id = struct.unpack_from("<Q", payload, 4)[0]
            cls = {_VARIANT_JOIN: Join, _VARIANT_DISCONNECT: Disconnect,
                   _VARIANT_DISCONNECT_ACK: DisconnectAck}[variant]
            return cls(client_id)
        if variant == _VARIANT_ERROR:
            message, _offset = _read_string(payload, 4)
            return ProxyError(message)
        if variant in (_VARIANT_PING, _VARIANT_PONG):
            value = struct.unpack_from("<H", payload, 4)[0]
            return Ping(value) if variant == _VARIANT_PING else Pong(value)
    except (struct.error, UnicodeDecodeError) as e:
        raise PacketError("Invalid control packet") from e
    return Unknown(variant)


async def write_preface(writer: asyncio.StreamWriter) -> None:
    """Write the CraftIP v1 preface (magic + u16 BE version)."""
    writer.write(MAGIC + struct.pack(">H", PROTOCOL_VERSION))
    await writer.drain()


async def read_preface(reader: asyncio.StreamReader, *, peek: bool = False) -> bool:
    """Read (or peek at) the CraftIP preface; returns ``False`` if it isn't one."""
    if peek:
        data = await reader.readexactly(len(MAGIC))
    else:
        data = await reader.readexactly(len(MAGIC))
    if data != MAGIC:
        return False
    version = struct.unpack(">H", await reader.readexactly(2))[0]
    return version == PROTOCOL_VERSION


async def write_packet(writer: asyncio.StreamWriter, packet: Packet) -> None:
    """Frame and write one packet."""
    writer.write(encode_packet(packet))
    await writer.drain()


async def read_packet(reader: asyncio.StreamReader) -> Packet | None:
    """Read one packet, returning ``None`` at a clean EOF."""
    header = await reader.readexactly(2)
    start = struct.unpack(">H", header)[0]
    length = start & ~DATA_FLAG
    if length > MAX_PACKET_SIZE:
        raise PacketError("Packet too long")
    payload = await reader.readexactly(length)
    buffer = bytearray(header + payload)
    return decode_packet(buffer)
