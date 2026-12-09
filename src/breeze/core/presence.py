"""Anonymous presence heartbeat for the Breeze website.

The app reports how many servers are running and how many players are online to
the public Breeze topic (see :data:`breeze.config.settings.PRESENCE_URL`). The
site uses those heartbeats to show live counters. Nothing else leaves the
machine.

The loop sends one heartbeat at startup, then every
:data:`PRESENCE_INTERVAL` seconds. A server starting or stopping can ask for an
early heartbeat with :func:`poke`.
"""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

_wake: asyncio.Event | None = None


def snapshot() -> tuple[int, int]:
    """``(running servers, online players)`` for every registered server."""
    from breeze.core import players  # pylint: disable=import-outside-toplevel
    from breeze.core import server_manager  # pylint: disable=import-outside-toplevel

    running = [server for server in server_manager.get_servers() if server.is_active]
    online = 0
    for server in running:
        status = players.status(server.id)
        online += max(0, status.online or 0)
    return len(running), online


def _version() -> str:
    try:
        from breeze.update import get_current_version  # pylint: disable=import-outside-toplevel

        return get_current_version()
    except Exception:  # pylint: disable=broad-exception-caught
        return ""


async def send_heartbeat() -> None:
    """Publish one presence heartbeat (never raises)."""
    from breeze.telemetry import send_event_async  # pylint: disable=import-outside-toplevel

    try:
        servers, online = snapshot()
        await send_event_async(
            "presence",
            {"servers": servers, "players": online, "v": _version()},
        )
    except Exception:  # pylint: disable=broad-exception-caught
        logger.exception("Can't send the Breeze presence heartbeat")


def poke() -> None:
    """Ask the running loop for an early heartbeat (server started or stopped)."""
    if _wake is not None:
        try:
            _wake.set()
        except RuntimeError:
            pass  # the loop is closing


async def run() -> None:
    """Send heartbeats until the task is cancelled (app shutdown)."""
    global _wake  # pylint: disable=global-statement
    from breeze.config.settings import PRESENCE_INTERVAL  # pylint: disable=import-outside-toplevel

    _wake = asyncio.Event()
    try:
        while True:
            await send_heartbeat()
            try:
                await asyncio.wait_for(_wake.wait(), timeout=PRESENCE_INTERVAL)
            except asyncio.TimeoutError:
                pass
            _wake.clear()
    finally:
        _wake = None
