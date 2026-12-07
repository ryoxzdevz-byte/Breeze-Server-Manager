"""Players and whitelist pages: cards, presence, quick actions and avatars."""

import asyncio
import json

import pytest
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, Signal
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QNetworkReply

from mcsc_gui.core import player_records, players
from mcsc_gui.core.players import PlayerStatus
from mcsc_gui.ui.pages import server_players, server_whitelist
from mcsc_gui.ui.pages.server_players import ServerPlayersPage
from mcsc_gui.ui.pages.server_whitelist import ServerWhitelistPage
from mcsc_gui.ui.server_events import ServerEvents


@pytest.fixture
def events():
    event = ServerEvents(track_registry=False)
    yield event
    event.close()


class FakeReply:
    """Network reply that never emits, so tests never touch the internet."""

    def __init__(self, payload: bytes = b""):
        self.payload = QByteArray(payload)
        self.aborted = False
        self.deleted = False

    def error(self):
        return QNetworkReply.NetworkError.NoError

    def readAll(self):  # noqa: N802 - Qt API
        return QByteArray(self.payload)

    def abort(self):
        self.aborted = True

    def deleteLater(self):  # noqa: N802 - Qt API
        self.deleted = True


class FakeManager(QObject):
    finished = Signal(object)
    instances = []

    def __init__(self, parent=None):
        super().__init__(parent)
        self.requests = []
        self.replies = []
        self.instances.append(self)

    def get(self, request):
        self.requests.append(request)
        reply = FakeReply()
        self.replies.append(reply)
        return reply


@pytest.fixture
def ui_harness(monkeypatch):
    """Run page work inline, record actions and stub the avatar network manager."""
    calls = []

    def fake_run_blocking(fn, *args, **kwargs):
        callback = kwargs.pop("on_success", None)
        for key in ("progress", "success", "disable", "on_error", "show_errors"):
            kwargs.pop(key, None)
        result = fn(*args, **kwargs)
        if callback is not None:
            callback(result)
        return None

    def fake_run_task(coro, **kwargs):
        try:
            result = asyncio.run(coro)
        except Exception as error:  # pylint: disable=broad-exception-caught
            callback = kwargs.get("on_error")
            if callback is not None:
                callback(error)
            return None
        callback = kwargs.get("on_success")
        if callback is not None:
            callback(result)
        return None

    async def fake_action(server, action, value, reason=""):
        calls.append((action, value, reason))

    FakeManager.instances.clear()
    # Other UI tests may have published a status without a tracker; start clean.
    monkeypatch.setattr(players, "status", lambda _server_id: PlayerStatus())
    monkeypatch.setattr(server_players, "QNetworkAccessManager", FakeManager)
    monkeypatch.setattr(server_players, "run_blocking", fake_run_blocking)
    monkeypatch.setattr(server_players, "run_task", fake_run_task)
    monkeypatch.setattr(server_whitelist, "run_blocking", fake_run_blocking)
    monkeypatch.setattr(server_whitelist, "run_task", fake_run_task)
    monkeypatch.setattr(player_records, "run_player_action", fake_action)
    return calls


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def test_players_page_builds_cards_and_presence(qtbot, make_server, events, ui_harness):
    server = make_server()
    write_json(server.server_dir / "usercache.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Alex"},
        {"uuid": "11111111-2222-3333-4444-555555555555", "name": "Steve"},
    ])
    write_json(server.server_dir / "whitelist.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Alex"}])
    write_json(server.server_dir / "ops.json", [
        {"uuid": "11111111-2222-3333-4444-555555555555", "name": "Steve"}])

    page = ServerPlayersPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.section == "players"
        assert page.page_title() == "Test · Players"
        assert list(page.cards) == ["Alex", "Steve"]
        assert {card.badge.text() for card in page.cards.values()} == {"UNKNOWN"}
        assert page.count_label.text() == "Online: –"
        texts = [item.text() for item in page.findChildren(type(page.count_label))]
        assert "Full player list from Query" not in texts

        page.on_players_changed(PlayerStatus(1, 20, ("alex",), source="query"))
        assert page.cards["Alex"].badge.text() == "ONLINE"
        assert page.cards["Steve"].badge.text() == "OFFLINE"
        assert page.count_label.text() == "Online: 1 / 20"
        assert page.source_label.text() == "Full player list from Query"
        chips = [item.text() for item in page.cards["Alex"].findChildren(type(page.count_label))]
        assert "Whitelisted" in chips
        assert "Banned" not in chips

        # A ping sample only has a few names: everyone else stays UNKNOWN.
        page.on_players_changed(PlayerStatus(15, 20, ("alex",), partial=True,
                                             source="status"))
        assert page.cards["Alex"].badge.text() == "ONLINE"
        assert page.cards["Steve"].badge.text() == "UNKNOWN"
        assert page.source_label.text() == "Partial player list from the status ping"

        assert page.cards["Alex"].avatar is not None
        assert FakeManager.instances  # an avatar requested a Crafatar image
        page.dispose()
        assert all(reply.aborted for manager in FakeManager.instances
                   for reply in manager.replies)
    finally:
        page.dispose()


def test_avatar_resolves_missing_uuid_by_name_and_loads_the_face(qtbot, ui_harness):
    """A player with no local UUID still gets their skin on Players/Whitelist."""
    server_players._UUID_CACHE.clear()

    record = player_records.PlayerRecord("Alex", None, False, False, True, False, None)
    avatar = server_players.PlayerAvatar(record)
    qtbot.addWidget(avatar)
    manager = FakeManager.instances[-1]
    assert len(manager.requests) == 1
    assert manager.requests[0].url().toString() == (
        "https://api.minecraftservices.com/minecraft/profile/lookup/name/Alex")
    fallback = avatar.pixmap().cacheKey()

    uuid = "8667ba71b85a4004af54457a9734eed7"
    manager.replies[0].payload = QByteArray(
        f'{{"id":"{uuid}","name":"Alex"}}'.encode())
    manager.finished.emit(manager.replies[0])
    assert len(manager.requests) == 2
    assert manager.requests[1].url().toString() == (
        "https://crafatar.com/avatars/8667ba71-b85a-4004-af54-457a9734eed7"
        "?size=64&overlay")
    assert server_players._UUID_CACHE["alex"] == uuid

    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    image.fill(0xFF0078C8)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    manager.replies[1].payload = QByteArray(bytes(buffer.data()))
    manager.finished.emit(manager.replies[1])
    assert avatar.pixmap().cacheKey() != fallback
    avatar.cancel()


def test_players_page_add_whitelist_and_quick_actions(qtbot, make_server, events,
                                                      ui_harness):
    server = make_server()
    write_json(server.server_dir / "usercache.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Alex"}])

    page = ServerPlayersPage(server, events)
    qtbot.addWidget(page)
    try:
        page.whitelist_name.setText("Newbie")
        page.add_button.click()
        assert ui_harness[-1] == ("add_whitelist", "Newbie", "")
        assert page.whitelist_name.text() == ""
        assert page.status.text() == "Added Newbie to the whitelist"

        page.cards["Alex"].op_button.click()
        assert ui_harness[-1] == ("grant_op", "Alex", "")

        page.reason_edit.setText("spam")
        page.cards["Alex"].ban_button.click()
        assert ui_harness[-1] == ("ban_player", "Alex", "spam")
        assert page.reason_edit.text() == ""

        page.ip_edit.setText("10.0.0.1")
        page.cards["Alex"].ban_ip_button.click()  # ban-ip resolves the name while online
        assert ui_harness[-1] == ("ban_ip", "10.0.0.1", "")
        assert page.ip_edit.text() == ""
        assert page.status.text() == "Banned the IP of Alex"
    finally:
        page.dispose()


def test_whitelist_page_lists_only_whitelisted_players(qtbot, make_server, events,
                                                       ui_harness):
    server = make_server()
    write_json(server.server_dir / "usercache.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Alex"},
        {"uuid": "11111111-2222-3333-4444-555555555555", "name": "Steve"},
        {"uuid": "22222222-3333-4444-5555-666666666666", "name": "Creeper"},
    ])
    write_json(server.server_dir / "whitelist.json", [
        {"uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Alex"},
        {"uuid": "11111111-2222-3333-4444-555555555555", "name": "Steve"},
    ])
    write_json(server.server_dir / "ops.json", [
        {"uuid": "22222222-3333-4444-5555-666666666666", "name": "Creeper"}])

    page = ServerWhitelistPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.section == "whitelist"
        assert page.page_title() == "Test · Whitelist"
        assert list(page.rows) == ["Alex", "Steve"]
        assert all(row.badge.text() == "UNKNOWN" for row in page.rows.values())

        page.name_edit.setText("Newbie")
        page.add_button.click()
        assert ui_harness[-1] == ("add_whitelist", "Newbie", "")
        assert page.name_edit.text() == ""
        assert page.status.text() == "Added Newbie to the whitelist"

        page.rows["Alex"].remove_button.click()
        assert ui_harness[-1] == ("remove_whitelist", "Alex", "")
        assert page.status.text() == "Removed Alex from the whitelist"

        page.on_players_changed(PlayerStatus(1, 20, ("STEVE",), source="query"))
        assert page.rows["Steve"].badge.text() == "ONLINE"
    finally:
        page.dispose()
