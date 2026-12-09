"""Anonymous presence heartbeat for the Breeze website.

The app no longer reports events to a third-party collector. While it runs it
publishes a tiny JSON heartbeat to a public ntfy.sh topic; the website
(``SITE_URL``) reads that topic and shows how many servers are online and how
many players are connected. Nothing else leaves the machine: event calls are
accepted for compatibility but stay local.

The heartbeat carries only a random install id, the number of running servers,
the number of online players and the app version. No account, no server name,
no address, no file or world data.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import Any

import requests

from breeze.config.settings import PRESENCE_URL, TELEMETRY_DIR_PATH

logger = logging.getLogger(__name__)

ALLOWED_EVENTS = {
    "app_start",
    "app_close",
    "server_create",
    "server_delete",
    "server_start",
    "server_stop",
    "settings_change",
    "presence",
}


class TelemetryClient:
    """Publishes the presence heartbeat and keeps the install id on disk."""

    def __init__(
        self,
        server_url: str = PRESENCE_URL,
        storage_dir: str | Path = TELEMETRY_DIR_PATH,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        self.uuid_file = self.storage_dir / "client.conf"
        if self.uuid_file.exists():
            self.client_uuid = self.uuid_file.read_text(encoding="utf-8").strip()
        else:
            self.client_uuid = str(uuid.uuid4())
            self.uuid_file.write_text(self.client_uuid, encoding="utf-8")

        self.flush_pending()

    def _save_pending(self, payload: dict[str, Any]) -> Path:
        """Write a payload to disk so it can be retried later. Returns its file."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        pending_file = self.storage_dir / f"pending_{timestamp}.json"
        with pending_file.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        return pending_file

    def _load_pending(self) -> list[Path]:
        """Return queued telemetry payloads."""
        return sorted(self.storage_dir.glob("pending_*.json"))

    def _send(self, payload: dict[str, Any], timeout: float = 5) -> bool:
        """Deliver a payload.

        Only the presence heartbeat goes to the network. Every other event is a
        no-op that reports success, so old queued payloads are deleted and
        nothing is sent to a third party.
        """
        if payload.get("event_name") != "presence":
            return True
        return self._publish_presence(payload, timeout)

    def _publish_presence(self, payload: dict[str, Any], timeout: float) -> bool:
        details = payload.get("details") or {}
        heartbeat = {
            "id": payload.get("client_id", self.client_uuid),
            "event": "presence",
            "v": str(details.get("v", "")),
            "servers": _count(details.get("servers")),
            "players": _count(details.get("players")),
        }
        try:
            response = requests.post(
                self.server_url or PRESENCE_URL,
                data=json.dumps(heartbeat),
                headers={
                    "Content-Type": "text/plain; charset=utf-8",
                    "Title": "Breeze",
                    "Priority": "low",
                    "Tags": "breeze",
                },
                timeout=timeout,
            )
            return response.status_code == 200
        except requests.RequestException:
            return False

    def _payload(self, event_name: str, details: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(event_name, str):
            raise TypeError("'event_name' is not a string")
        if details is not None and not isinstance(details, dict):
            raise TypeError("Invalid 'details' dict")
        if event_name not in ALLOWED_EVENTS:
            raise ValueError("'event_name' not allowed")
        return {
            "client_id": self.client_uuid,
            "event_name": event_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": dict(details or {}),
        }

    @staticmethod
    def _delayed(payload: dict[str, Any]) -> dict[str, Any]:
        """Copy of ``payload`` marked as sent later than it happened."""
        return {**payload, "details": {**payload["details"], "delayed": True}}

    def send_event(self, event_name: str, details: dict[str, Any] | None = None) -> None:
        """Send an event, or queue it locally when telemetry is unavailable.

        Presence is periodic, so a failed heartbeat is simply dropped: queueing
        it would publish stale counts at the next start.
        """
        payload = self._payload(event_name, details)
        if not self._send(payload) and event_name != "presence":
            self._save_pending(self._delayed(payload))

    def send_event_durable(self, event_name: str, details: dict[str, Any] | None = None,
                           timeout: float = 2) -> None:
        """Queue the event on disk first, then try to send it.

        For events sent while the process may be killed at any moment (the OS
        shutting down): if the send doesn't complete, the queued copy is sent
        at the next start by :meth:`flush_pending`.
        """
        payload = self._payload(event_name, details)
        pending_file = self._save_pending(self._delayed(payload))
        if self._send(payload, timeout=timeout):
            pending_file.unlink(missing_ok=True)

    def flush_pending(self) -> None:
        """Retry all pending payloads and delete those that are successfully sent."""
        for file in self._load_pending():
            try:
                with file.open("r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                if self._send(payload):
                    file.unlink(missing_ok=True)
            except Exception:  # pragma: no cover - best effort retry logic
                continue


def _count(value: Any) -> int:
    """A non-negative integer for the website counters."""
    try:
        return max(0, min(9999, int(value)))
    except (TypeError, ValueError):
        return 0


@cache
def get_telemetry_client() -> TelemetryClient:
    """Shared telemetry client, created on first use."""
    return TelemetryClient()


def _send_event_blocking(event_name: str, details: dict[str, Any] | None) -> None:
    get_telemetry_client().send_event(event_name, details)


async def send_event_async(event_name: str, details: dict[str, Any] | None = None) -> None:
    """Send an event from a worker thread, so the event loop (and the UI) never blocks."""
    await asyncio.to_thread(_send_event_blocking, event_name, details)
