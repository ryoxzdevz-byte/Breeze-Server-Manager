"""CraftIP identity, framing, per-server settings, tunnels and fork catalogs."""

import asyncio
from pathlib import Path
from unittest import mock

from breeze_core import ServerState, ServerType
from breeze_core.servers import SERVER_CLASSES
from breeze_core import versions

from breeze.core import craftip
from breeze.core import server_manager as sm
from breeze.core import user_settings
from breeze.core.craftip.identity import PrivateKey, create_challenge
from breeze.core.craftip.protocol import (
    Data,
    ProxyHello,
    decode_packet,
    encode_packet,
)
from breeze.core.craftip.relay import RelayServer
from breeze.core.craftip.tunnel import TunnelClient

from test_backups import app, make_registered  # noqa: F401  pylint: disable=unused-import


# Compatibility vector from CraftIP protocol/src/crypto.rs.
VECTOR_KEY = bytes([
    48, 81, 2, 1, 1, 48, 5, 6, 3, 43, 101, 112, 4, 34, 4, 32, 139, 81, 49, 130,
    164, 90, 45, 62, 101, 152, 49, 216, 87, 225, 252, 185, 112, 158, 0, 115, 53,
    155, 73, 37, 232, 159, 228, 230, 31, 180, 144, 103, 129, 33, 0, 192, 167, 235,
    13, 200, 199, 33, 242, 182, 72, 244, 223, 218, 48, 255, 38, 179, 46, 240, 69,
    208, 131, 240, 87, 53, 26, 24, 253, 144, 23, 112, 38,
])


def test_identity_vector_and_challenge_signature():
    key = PrivateKey(VECTOR_KEY)
    assert len(str(key)) == 166
    assert key.hostname() == "3grfiewn7rkrpizi11dm.t.craftip.net"
    assert key.public_key.hostname() == "3grfiewn7rkrpizi11dm.t.craftip.net"
    assert key.hostname(".t.crafty.net").endswith(".t.crafty.net")  # old default still works

    key = PrivateKey.generate()
    challenge = create_challenge()
    signature = key.sign(challenge)
    assert len(challenge) == len(signature) == 64
    assert key.public_key.verify(challenge, signature)
    assert not key.public_key.verify(challenge, b"\x00" * 64)


def test_control_and_data_framing_roundtrip():
    hello = ProxyHello(hostname="abc.t.craftip.net", public_key=b"\x01" * 32)
    decoded = decode_packet(bytearray(encode_packet(hello)))
    assert decoded == hello

    data = Data(7, b"minecraft bytes")
    buffer = bytearray(encode_packet(data))
    # The high bit marks data frames; the length covers client id + payload.
    assert buffer[0] & 0x80
    assert decode_packet(buffer) == data
    assert not buffer


def _isolated_settings(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(user_settings, "USER_SETTINGS_PATH", str(tmp_path / "settings.json"))


def test_server_config_address_and_key_are_immediate(app, monkeypatch, tmp_path):  # noqa: F811
    _isolated_settings(monkeypatch, tmp_path)
    server = make_registered(app)

    config = craftip.configure_server(
        server, enabled=True, relay_host="relay.example.test", relay_port=12345,
        suffix=".test", bandwidth_kbps=128,
    )
    assert config.enabled is True
    assert config.bandwidth_kbps == 128

    host = craftip.ensure_address(server)
    assert host == craftip.address(server)
    assert host.endswith(".test")
    assert len(host.split(".")[0]) == 20
    assert (server.server_dir / craftip.manager.KEY_FILENAME).is_file()
    assert sm.prefs.get(server.id, craftip.manager.PREF_BANDWIDTH) == 128


def test_public_relay_defaults_and_stale_local_defaults_are_migrated(  # noqa: F811
        app, monkeypatch, tmp_path):
    _isolated_settings(monkeypatch, tmp_path)
    assert user_settings.CRAFTIP_DEFAULT_SUFFIX == ".t.craftip.net"
    assert user_settings.CRAFTIP_DEFAULT_RELAY_HOST == "craftip.net"
    assert user_settings.CRAFTIP_DEFAULT_RELAY_PORT == 25565
    config = craftip.global_config()
    assert (config.suffix, config.relay_host, config.relay_port) == (
        ".t.craftip.net", "craftip.net", 25565)

    # Installs that saved the old local/default values are moved to the public
    # relay, which is the only one with wildcard DNS out of the box.
    settings = user_settings.UserSettings()
    settings.update_settings(craftip_suffix=".t.crafty.net",
                             craftip_relay_host="127.0.0.1", craftip_relay_port=25576)
    config = craftip.global_config()
    assert (config.suffix, config.relay_host, config.relay_port) == (
        ".t.craftip.net", "craftip.net", 25565)

    server = make_registered(app)
    craftip.configure_server(server, suffix=".t.crafty.net",
                             relay_host="127.0.0.1", relay_port=25576)
    config = craftip.server_config(server)
    assert (config.suffix, config.relay_host, config.relay_port) == (
        ".t.craftip.net", "craftip.net", 25565)
    # Genuinely custom values are still preserved.
    craftip.configure_server(server, suffix=".example.test",
                             relay_host="relay.example.test", relay_port=12345)
    config = craftip.server_config(server)
    assert (config.suffix, config.relay_host, config.relay_port) == (
        ".example.test", "relay.example.test", 12345)


def test_info_reports_whether_the_server_is_online(app, monkeypatch, tmp_path):  # noqa: F811
    _isolated_settings(monkeypatch, tmp_path)
    server = make_registered(app)
    craftip.configure_server(server, enabled=True)
    craftip.ensure_address(server)

    assert craftip.info(server)["address"].endswith(".t.craftip.net")
    assert craftip.info(server)["server_online"] is False
    for state in (ServerState.STARTING, ServerState.RUNNING, ServerState.STOPPING):
        server._state = state  # pylint: disable=protected-access
        assert craftip.info(server)["server_online"] is True
    server._state = ServerState.STOPPED  # pylint: disable=protected-access
    assert craftip.info(server)["server_online"] is False


async def test_create_server_applies_port_and_craftip_options(app, monkeypatch, tmp_path):  # noqa: F811
    _isolated_settings(monkeypatch, tmp_path)
    server = make_registered(app)
    calls = []

    async def fake_create(*args, **kwargs):
        calls.append((args, kwargs))
        server.config.port = kwargs["port"]
        return server

    async def fake_send(event, details=None):
        return None

    with mock.patch.object(app.manager, "create_async", side_effect=fake_create), \
            mock.patch.object(sm, "send_event_async", fake_send):
        created = await sm.create_server(
            "New", "1.21.4", ServerType.PAPER, 2, True, port=25570,
            craftip_enabled=True, craftip_relay_host="127.0.0.1",
            craftip_relay_port=25576, craftip_suffix=".test",
            craftip_bandwidth_kbps=64,
        )

    assert created is server
    assert calls[0][1]["port"] == 25570
    assert server.config.port == 25570
    assert craftip.server_config(created).enabled is True
    assert craftip.address(created).endswith(".test")


async def test_server_lifecycle_starts_and_stops_tunnel(app, monkeypatch):  # noqa: F811
    server = make_registered(app)
    craftip.configure_server(server, enabled=True, suffix=".test")
    calls = []

    async def fake_start_tunnel(target):
        calls.append(("start", target.id))

    async def fake_stop_tunnel(target):
        calls.append(("stop", target.id))

    async def fake_start():
        return None

    monkeypatch.setattr(craftip, "start_tunnel", fake_start_tunnel)
    monkeypatch.setattr(craftip, "stop_tunnel", fake_stop_tunnel)
    monkeypatch.setattr(server, "start", fake_start)

    await sm.start_server(server)
    await sm.stop_server(server)
    assert calls == [("start", server.id), ("stop", server.id)]


async def test_relay_routes_minecraft_traffic():
    async def echo(reader, writer):
        try:
            while data := await reader.read(16 * 1024):
                writer.write(data)
                await writer.drain()
        finally:
            writer.close()

    local = await asyncio.start_server(echo, "127.0.0.1", 0)
    local_port = local.sockets[0].getsockname()[1]
    relay = RelayServer("127.0.0.1", 0)
    await relay.serve()
    relay_port = relay._server.sockets[0].getsockname()[1]  # pylint: disable=protected-access

    key = PrivateKey.generate()
    hostname = key.hostname(".test")
    statuses = []
    client = TunnelClient(
        "test", relay.host, relay_port, local_port, hostname, key,
        on_status=lambda _id, status: statuses.append(status),
    )
    client.start()
    try:
        for _ in range(500):
            if client.status.state == "connected":
                break
            await asyncio.sleep(0.01)
        assert client.status.state == "connected", statuses

        def varint(value: int) -> bytes:
            out = bytearray()
            while True:
                byte = value & 0x7F
                value >>= 7
                if value:
                    out.append(byte | 0x80)
                else:
                    out.append(byte)
                    return bytes(out)

        payload = (varint(0) + varint(767) + varint(len(hostname))
                   + hostname.encode() + b"\x00\x64" + varint(2))
        handshake = varint(len(payload)) + payload
        reader, writer = await asyncio.open_connection(relay.host, relay_port)
        writer.write(handshake + b"hello")
        await writer.drain()
        reply = await asyncio.wait_for(reader.read(64), 5)
        assert b"hello" in reply
        writer.close()
        await writer.wait_closed()
    finally:
        client.stop()
        await relay.close()
        local.close()
        await local.wait_closed()


def test_all_requested_forks_are_available():
    expected = {
        ServerType.VANILLA, ServerType.PAPER, ServerType.PURPUR,
        ServerType.PUFFERFISH, ServerType.LEAVES, ServerType.FOLIA,
        ServerType.SPIGOT, ServerType.FABRIC, ServerType.FORGE,
        ServerType.NEOFORGE, ServerType.QUILT, ServerType.MOHIST,
        ServerType.MAGMA, ServerType.CRAFTBUKKIT,
    }
    assert set(ServerType) == expected
    assert set(sm.SERVER_TYPES) == {int(t) for t in expected}
    assert set(SERVER_CLASSES) == expected
    assert SERVER_CLASSES[ServerType.QUILT].__name__ == "QuiltServer"
    assert SERVER_CLASSES[ServerType.MOHIST].__name__ == "MohistServer"
    assert SERVER_CLASSES[ServerType.NEOFORGE].__name__ == "NeoForgeServer"
    assert set(versions.DEFAULT_SOURCES) | set(versions.DEFAULT_FETCHERS) == expected

    purpur_files = SERVER_CLASSES[ServerType.PURPUR].CONFIG_FILES
    assert "purpur.yml" in purpur_files
    assert "config/purpur-global.yml" in purpur_files
    assert "config/purpur-world-defaults.yml" in purpur_files
    assert "config/folia-global.yml" in SERVER_CLASSES[ServerType.FOLIA].CONFIG_FILES
    assert "config/neoforge-common.toml" in SERVER_CLASSES[ServerType.NEOFORGE].CONFIG_FILES


def test_quilt_catalog_uses_official_installer(monkeypatch):
    monkeypatch.setattr(versions, "_get_json", lambda url, timeout: [
        {"version": "1.21.4", "stable": True},
        {"version": "25w01a", "stable": False},
    ])
    result = versions._fetch_quilt(1)
    assert result == {"1.21.4": versions.QUILT_INSTALLER_URL}

    catalog = versions.VersionCatalog(fetchers={ServerType.QUILT: versions._fetch_quilt})
    assert catalog.download_url(ServerType.QUILT, "1.21.4") == versions.QUILT_INSTALLER_URL


def test_catalog_shows_versions_when_a_fork_has_no_stable_release(monkeypatch):
    monkeypatch.setattr(versions, "_get_json", lambda url, timeout: {"versions": [
        {"version": "21.1.70-beta",
         "installerUrl": "https://example.test/magma-installer.jar"},
    ]})
    catalog = versions.VersionCatalog(fetchers={ServerType.MAGMA: versions._fetch_magma})
    assert catalog.versions(ServerType.MAGMA) == ["21.1.70-beta"]
    assert catalog.download_url(ServerType.MAGMA, "21.1.70-beta") == \
        "https://example.test/magma-installer.jar"


def test_tunnel_uses_the_configured_interface_and_retries_a_booting_server(monkeypatch):
    from breeze.core.craftip import tunnel

    assert tunnel._local_host(None) == "127.0.0.1"  # pylint: disable=protected-access
    assert tunnel._local_host("0.0.0.0") == "127.0.0.1"
    assert tunnel._local_host("localhost") == "127.0.0.1"
    assert tunnel._local_host("192.168.1.7") == "192.168.1.7"

    key = PrivateKey.generate()
    client = TunnelClient(
        "srv", "relay.test", 25565, 25525, key.hostname(".test"), key,
        local_host="192.168.1.7",
    )
    attempts = []

    async def fail(*_args, **_kwargs):
        attempts.append(_args)
        raise OSError("connection refused")

    async def no_sleep(_delay):
        return None

    monkeypatch.setattr(asyncio, "open_connection", fail)
    monkeypatch.setattr(tunnel.asyncio, "sleep", no_sleep)

    try:
        asyncio.run(client._connect_once())  # pylint: disable=protected-access
    except ConnectionError as error:
        message = str(error)
    else:  # pragma: no cover - the retry loop must give up
        raise AssertionError("the tunnel should report the unreachable local port")

    # The tunnel retries while Minecraft is still opening the port, and the
    # error names the real interface instead of a misleading 127.0.0.1.
    assert len(attempts) == 6
    assert attempts[0] == ("192.168.1.7", 25525)
    assert "192.168.1.7:25525" in message

