"""CraftIP settings, identities and tunnel lifecycle for Breeze servers.

The server registry and its JSON schema are left untouched: every CraftIP
setting lives in the existing per-server preferences, while the private key is
stored inside the server folder so it survives exports and backups.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from mcsc import MinecraftServer, ServerState

from mcsc_gui.core.craftip.identity import PrivateKey
from mcsc_gui.core.craftip.relay import RelayServer
from mcsc_gui.core.craftip.tunnel import TunnelClient, TunnelStatus
from mcsc_gui.core.user_settings import (
    CRAFTIP_DEFAULT_BANDWIDTH_KBPS,
    CRAFTIP_DEFAULT_LOCAL_RELAY,
    CRAFTIP_DEFAULT_RELAY_HOST,
    CRAFTIP_DEFAULT_RELAY_PORT,
    CRAFTIP_DEFAULT_SUFFIX,
    LEGACY_CRAFTIP_RELAY_HOST,
    LEGACY_CRAFTIP_RELAY_PORT,
    LEGACY_CRAFTIP_SUFFIX,
    UserSettings,
)

logger = logging.getLogger(__name__)

KEY_FILENAME = "craftip.key"
PREF_ENABLED = "craftip_enabled"
PREF_RELAY_HOST = "craftip_relay_host"
PREF_RELAY_PORT = "craftip_relay_port"
PREF_SUFFIX = "craftip_suffix"
PREF_BANDWIDTH = "craftip_bandwidth_kbps"
PREF_KEY = "craftip_key"

DEFAULT_RELAY_PORT = CRAFTIP_DEFAULT_RELAY_PORT


def _server_prefs():
    """The live preferences store.

    Imported lazily because ``server_manager`` calls the CraftIP facade from the
    server lifecycle; a module-level import would make the two depend on each
    other. Reading the attribute here also keeps tests that replace
    ``server_manager.prefs`` working.
    """
    from mcsc_gui.core import server_manager as sm  # pylint: disable=import-outside-toplevel

    return sm.prefs


@dataclass(frozen=True)
class CraftIPConfig:
    """Effective CraftIP settings of one server."""

    enabled: bool = False
    relay_host: str = CRAFTIP_DEFAULT_RELAY_HOST
    relay_port: int = CRAFTIP_DEFAULT_RELAY_PORT
    suffix: str = CRAFTIP_DEFAULT_SUFFIX
    bandwidth_kbps: int = CRAFTIP_DEFAULT_BANDWIDTH_KBPS

    def as_dict(self) -> dict:
        return asdict(self)


def _global_settings() -> dict:
    return UserSettings().user_settings


def _normalize_suffix(value: object) -> str:
    """Migrate a stale default domain; keep genuinely custom suffixes as-is."""
    suffix = str(value or CRAFTIP_DEFAULT_SUFFIX)
    return CRAFTIP_DEFAULT_SUFFIX if suffix == LEGACY_CRAFTIP_SUFFIX else suffix


def _normalize_relay_host(value: object) -> str:
    """Migrate the old local default to the public relay."""
    host = str(value or CRAFTIP_DEFAULT_RELAY_HOST).strip()
    return CRAFTIP_DEFAULT_RELAY_HOST if host == LEGACY_CRAFTIP_RELAY_HOST else host


def _normalize_relay_port(value: object) -> int:
    """Migrate the old local relay port to the public relay port."""
    try:
        port = int(value)
    except (TypeError, ValueError):
        return CRAFTIP_DEFAULT_RELAY_PORT
    return CRAFTIP_DEFAULT_RELAY_PORT if port == LEGACY_CRAFTIP_RELAY_PORT else port


def global_config() -> CraftIPConfig:
    """CraftIP defaults from the app settings dialog."""
    values = _global_settings()
    port = _normalize_relay_port(values.get("craftip_relay_port"))
    try:
        bandwidth = int(values.get("craftip_bandwidth_kbps", CRAFTIP_DEFAULT_BANDWIDTH_KBPS))
    except (TypeError, ValueError):
        bandwidth = CRAFTIP_DEFAULT_BANDWIDTH_KBPS
    return CraftIPConfig(
        relay_host=_normalize_relay_host(values.get("craftip_relay_host")),
        relay_port=port,
        suffix=_normalize_suffix(values.get("craftip_suffix")),
        bandwidth_kbps=max(0, bandwidth),
    )


def server_config(server: MinecraftServer) -> CraftIPConfig:
    """CraftIP settings of ``server``, falling back to the app defaults."""
    defaults = global_config()
    prefs = _server_prefs()
    port = _normalize_relay_port(prefs.get(server.id, PREF_RELAY_PORT, defaults.relay_port))
    try:
        bandwidth = int(prefs.get(server.id, PREF_BANDWIDTH, defaults.bandwidth_kbps))
    except (TypeError, ValueError):
        bandwidth = defaults.bandwidth_kbps
    return CraftIPConfig(
        enabled=prefs.get(server.id, PREF_ENABLED, False) is True,
        relay_host=_normalize_relay_host(prefs.get(server.id, PREF_RELAY_HOST)
                                         or defaults.relay_host),
        relay_port=port,
        suffix=_normalize_suffix(prefs.get(server.id, PREF_SUFFIX) or defaults.suffix),
        bandwidth_kbps=max(0, bandwidth),
    )


def configure_server(server: MinecraftServer, *, enabled: bool | None = None,
                     relay_host: str | None = None, relay_port: int | None = None,
                     suffix: str | None = None, bandwidth_kbps: int | None = None,
                     key: str | None = None) -> CraftIPConfig:
    """Persist per-server CraftIP overrides and return the effective config."""
    values = {
        PREF_ENABLED: enabled,
        PREF_RELAY_HOST: _normalize_relay_host(relay_host) if relay_host is not None else None,
        PREF_RELAY_PORT: _normalize_relay_port(relay_port) if relay_port is not None else None,
        PREF_SUFFIX: _normalize_suffix(suffix) if suffix is not None else None,
        PREF_BANDWIDTH: bandwidth_kbps,
        PREF_KEY: key,
    }
    for name, value in values.items():
        if value is not None:
            _server_prefs().set(server.id, name, value)
    return server_config(server)


def _key_path(server: MinecraftServer) -> Path:
    return server.server_dir / KEY_FILENAME


def private_key(server: MinecraftServer, *, create: bool = True) -> PrivateKey | None:
    """Load the server's CraftIP key, generating it on first use."""
    path = _key_path(server)
    if path.is_file():
        try:
            return PrivateKey.from_hex(path.read_text(encoding="utf-8").strip())
        except ValueError as e:
            logger.warning("Invalid CraftIP key in %s: %s", path, e)
    saved = _server_prefs().get(server.id, PREF_KEY)
    if saved:
        try:
            return PrivateKey.from_hex(str(saved))
        except ValueError:
            pass
    if not create:
        return None
    key = PrivateKey.generate()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(key), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    _server_prefs().set(server.id, PREF_KEY, str(key))
    return key


def address(server: MinecraftServer) -> str | None:
    """The CraftIP hostname of ``server``, or ``None`` if it has no key yet."""
    key = private_key(server, create=False)
    if key is None:
        return None
    return key.hostname(server_config(server).suffix)


def ensure_address(server: MinecraftServer) -> str:
    """Generate the key if needed and return the immediate CraftIP address."""
    key = private_key(server)
    assert key is not None
    host = key.hostname(server_config(server).suffix)
    _server_prefs().set(server.id, PREF_KEY, str(key))
    return host


def reset_key(server: MinecraftServer) -> str:
    """Give the server a new identity (used when cloning/importing)."""
    path = _key_path(server)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = PrivateKey.generate()
    path.write_text(str(key), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    _server_prefs().set(server.id, PREF_KEY, str(key))
    return key.hostname(server_config(server).suffix)


def copy_config(source: MinecraftServer, target: MinecraftServer) -> None:
    """Copy the CraftIP settings of ``source`` to a clone/imported server.

    The identity is deliberately not copied: a new server must not impersonate
    the original one even when its folder (and key file) was duplicated.
    """
    for name in (PREF_ENABLED, PREF_RELAY_HOST, PREF_RELAY_PORT, PREF_SUFFIX,
                 PREF_BANDWIDTH):
        value = _server_prefs().get(source.id, name)
        if value is not None:
            _server_prefs().set(target.id, name, value)
    if _key_path(target).is_file() or _server_prefs().get(target.id, PREF_KEY):
        reset_key(target)


def reset_identity(server: MinecraftServer) -> None:
    """Replace an imported key with a fresh identity, if the server has one."""
    if _key_path(server).is_file() or _server_prefs().get(server.id, PREF_KEY):
        reset_key(server)


def info(server: MinecraftServer) -> dict:
    """Snapshot shown by the overview page.

    ``server_online`` tells the UI whether players can connect at all: the
    tunnel is only useful while the Minecraft process is up. Both signals are
    checked because a server can be starting/stopping without being RUNNING.
    """
    config = server_config(server)
    host = address(server)
    status = tunnel_status(server.id)
    return {
        "enabled": config.enabled,
        "server_online": bool(server.is_active) or server.state is ServerState.RUNNING,
        "address": host,
        "port": server.config.port,
        "relay_host": config.relay_host,
        "relay_port": config.relay_port,
        "bandwidth_kbps": config.bandwidth_kbps,
        "state": status.state,
        "clients": status.clients,
        "ping_ms": status.ping_ms,
        "error": status.error,
    }


# --------------------------------------------------------------------- tunnels

_clients: dict[str, TunnelClient] = {}
_clients_lock = threading.Lock()
_statuses: dict[str, TunnelStatus] = {}


def _on_status(server_id: str, status: TunnelStatus) -> None:
    _statuses[server_id] = status


def tunnel_status(server_id: str) -> TunnelStatus:
    with _clients_lock:
        client = _clients.get(server_id)
    return client.status if client is not None else _statuses.get(
        server_id, TunnelStatus()
    )


async def start_tunnel(server: MinecraftServer) -> None:
    """Start (or restart) the server's CraftIP tunnel on the running loop."""
    config = server_config(server)
    if not config.enabled:
        await stop_tunnel(server)
        return
    host = ensure_address(server)
    key = private_key(server)
    assert key is not None
    with _clients_lock:
        client = TunnelClient(
            server_id=server.id,
            relay_host=config.relay_host,
            relay_port=config.relay_port,
            local_port=server.config.port,
            local_host=server.config.address,
            hostname=host,
            key=key,
            bandwidth_kbps=config.bandwidth_kbps,
            on_status=_on_status,
        )
        _clients[server.id] = client
        client.start()


async def stop_tunnel(server: MinecraftServer) -> None:
    """Stop the server's CraftIP tunnel."""
    with _clients_lock:
        client = _clients.pop(server.id, None)
    if client is not None:
        client.stop()
    _statuses[server.id] = TunnelStatus(state="disabled")


async def stop_all_tunnels() -> None:
    """Stop every CraftIP tunnel (used when Breeze quits)."""
    with _clients_lock:
        clients = list(_clients.values())
        _clients.clear()
    for client in clients:
        client.stop()


# --------------------------------------------------------------- local relay

class _RelayThread:
    """Run a :class:`RelayServer` in a daemon thread with its own loop."""

    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.server: RelayServer | None = None
        self.ready = threading.Event()
        self.error: Exception | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, host: str, port: int) -> bool:
        if self.running:
            return True
        self.ready.clear()
        self.error = None
        self.thread = threading.Thread(
            target=self._run, args=(host, port), name="craftip-relay", daemon=True
        )
        self.thread.start()
        self.ready.wait(5)
        if self.error is not None:
            logger.warning("Can't start CraftIP relay: %s", self.error)
            self.thread = None
            return False
        return self.running

    def _run(self, host: str, port: int) -> None:
        loop = asyncio.new_event_loop()
        self.loop = loop
        asyncio.set_event_loop(loop)

        async def boot() -> None:
            self.server = RelayServer(host, port)
            try:
                await self.server.serve()
            except Exception as e:  # pylint: disable=broad-exception-caught
                self.error = e

        loop.run_until_complete(boot())
        self.ready.set()
        if self.error is None:
            loop.run_forever()
        loop.close()
        self.loop = None
        self.server = None

    def stop(self) -> None:
        loop = self.loop
        server = self.server
        thread = self.thread
        if loop is not None and server is not None:
            async def shutdown() -> None:
                await server.close()
                loop.stop()

            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(shutdown()))
        if thread is not None:
            thread.join(timeout=5)
        self.thread = None


_relay = _RelayThread()


def relay_running() -> bool:
    return _relay.running


def _is_local_host(host: str) -> bool:
    return host.strip().lower() in {"127.0.0.1", "localhost", "::1", "0.0.0.0", ""}


def start_local_relay() -> bool:
    """Start the local relay if enabled in the app settings.

    A public relay host is never bound here: that endpoint belongs to the
    service operator. The local option only applies to loopback addresses.
    """
    if not _global_settings().get("craftip_local_relay", CRAFTIP_DEFAULT_LOCAL_RELAY):
        return False
    config = global_config()
    if not _is_local_host(config.relay_host):
        return False
    host = config.relay_host.strip() or CRAFTIP_DEFAULT_RELAY_HOST
    return _relay.start(host, config.relay_port)


def stop_local_relay() -> None:
    _relay.stop()
