"""Presence heartbeat: counts, payload and the network-only path."""

from __future__ import annotations

import json
import socket
import threading
from types import SimpleNamespace
from unittest import mock

from breeze import telemetry
from breeze.core import presence


def make_client(tmp_path):
    return telemetry.TelemetryClient("https://ntfy.invalid/topic", tmp_path / "telemetry")


class FakeResponse:
    status_code = 200


def test_presence_payload_is_minimal_and_anonymous(tmp_path):
    client = make_client(tmp_path)
    with mock.patch.object(telemetry.requests, "post", return_value=FakeResponse()) as post:
        client.send_event("presence", {"servers": 2, "players": 3, "v": "0.4",
                                       "name": "should not leak", "port": 25565})

    body = json.loads(post.call_args.kwargs["data"])
    assert body == {
        "id": client.client_uuid,
        "event": "presence",
        "v": "0.4",
        "servers": 2,
        "players": 3,
    }
    assert post.call_args.args[0] == "https://ntfy.invalid/topic"


def test_plain_events_never_hit_the_network(tmp_path):
    client = make_client(tmp_path)
    with mock.patch.object(telemetry.requests, "post") as post:
        client.send_event("server_start", {"name": "secret", "port": 25565})
        client.send_event("app_start", {"version": "0.4"})
        post.assert_not_called()
    assert client._load_pending() == []  # pylint: disable=protected-access


def test_failed_presence_is_not_queued(tmp_path):
    client = make_client(tmp_path)
    with mock.patch.object(telemetry.requests, "post", side_effect=telemetry.requests.RequestException):
        client.send_event("presence", {"servers": 1, "players": 0, "v": "0.4"})
    assert client._load_pending() == []  # pylint: disable=protected-access


def test_snapshot_counts_running_servers_and_players(monkeypatch):
    running = SimpleNamespace(id="a", is_active=True)
    stopped = SimpleNamespace(id="b", is_active=False)
    monkeypatch.setattr("breeze.core.server_manager.get_servers", lambda: [running, stopped])
    monkeypatch.setattr("breeze.core.players.status",
                        lambda server_id: SimpleNamespace(online=4 if server_id == "a" else 9))
    assert presence.snapshot() == (1, 4)


def test_snapshot_treats_unknown_players_as_zero(monkeypatch):
    running = SimpleNamespace(id="a", is_active=True)
    monkeypatch.setattr("breeze.core.server_manager.get_servers", lambda: [running])
    monkeypatch.setattr("breeze.core.players.status",
                        lambda _server_id: SimpleNamespace(online=None))
    assert presence.snapshot() == (1, 0)


def test_snapshot_counts_a_server_that_still_listens(monkeypatch):
    """A server left running after the app lost track still counts on the site."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    orphan = SimpleNamespace(id="a", is_active=False,
                             config=SimpleNamespace(port=port))
    monkeypatch.setattr("breeze.core.server_manager.get_servers", lambda: [orphan])
    monkeypatch.setattr("breeze.core.players.status",
                        lambda _server_id: SimpleNamespace(online=2))
    try:
        assert presence.snapshot() == (1, 2)
    finally:
        listener.close()


def test_send_heartbeat_publishes_the_snapshot(monkeypatch):
    monkeypatch.setattr(presence, "snapshot", lambda: (3, 7))
    sent = []

    async def fake_send(event, details=None):
        sent.append((event, details))

    monkeypatch.setattr("breeze.telemetry.send_event_async", fake_send)
    monkeypatch.setattr(presence, "_version", lambda: "0.4")

    import asyncio

    asyncio.run(presence.send_heartbeat())
    assert sent == [("presence", {"servers": 3, "players": 7, "v": "0.4"})]


def test_poke_is_safe_without_a_running_loop():
    presence.poke()  # no loop yet: just a no-op


def test_poke_wakes_the_running_loop(monkeypatch):
    event = threading.Event()
    fake_wake = mock.Mock()
    fake_wake.set.side_effect = event.set
    monkeypatch.setattr(presence, "_wake", fake_wake)
    presence.poke()
    assert event.is_set()
