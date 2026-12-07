"""CraftIP integration for Breeze.

The public API is the small :mod:`~mcsc_gui.core.craftip.manager` facade used by
the GUI; the other modules are the interoperable CraftIP v1 implementation.
"""

from mcsc_gui.core.craftip.manager import (
    CraftIPConfig,
    address,
    configure_server,
    copy_config,
    ensure_address,
    global_config,
    info,
    relay_running,
    reset_identity,
    reset_key,
    server_config,
    start_local_relay,
    start_tunnel,
    stop_all_tunnels,
    stop_local_relay,
    stop_tunnel,
    tunnel_status,
)

__all__ = [
    "CraftIPConfig",
    "address",
    "configure_server",
    "copy_config",
    "ensure_address",
    "global_config",
    "info",
    "relay_running",
    "reset_identity",
    "reset_key",
    "server_config",
    "start_local_relay",
    "start_tunnel",
    "stop_all_tunnels",
    "stop_local_relay",
    "stop_tunnel",
    "tunnel_status",
]
