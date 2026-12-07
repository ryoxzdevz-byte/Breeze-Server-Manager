"""Grouped server.properties controls on the Settings page."""

from unittest import mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit

from mcsc_gui.core import discord_bot, secure_store
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.server_prefs import ServerPrefs
from mcsc_gui.ui import config_help
from mcsc_gui.ui.pages.server_settings import ServerSettingsPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.server_setting_specs import GROUPS

GROUPS_NOTE = "Only the essentials are here. Advanced keys stay in Configuration."
RESTART_NOTE = "Changes apply at the next start."


@pytest.fixture
def events():
    events_ = ServerEvents(track_registry=False)
    yield events_
    events_.close()


@pytest.fixture
def server(make_server, events):
    server_ = make_server()
    events.attach(server_)
    return server_


def open_page(qtbot, server, events):
    page = ServerSettingsPage(server, events)
    qtbot.addWidget(page)
    page.resize(1100, 760)
    page.show()
    return page


def write_properties(server, values):
    (server.path / "server.properties").write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")


def test_grouped_cards_are_scrollable_and_avoid_query_keys(qtbot, server, events):
    page = open_page(qtbot, server, events)
    try:
        titles = {item.text() for item in page.findChildren(QLabel)}
        for title in ("SERVER", "BACKUPS & STARTUP", "BREEZE INTEGRATION",
                      "SERVER SETTINGS"):
            assert title in titles
            assert title in page.cards
        assert page.scroll.widgetResizable()
        assert page.scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert GROUPS_NOTE in titles
        assert RESTART_NOTE in titles
        assert not page.properties_note.isVisible()
        assert "enable-query" not in page.setting_rows
        assert "query.port" not in page.setting_rows
        assert len(page.setting_rows) == sum(len(group.specs) for group in GROUPS)
    finally:
        page.dispose()


def test_rows_show_values_from_disk(qtbot, server, events):
    write_properties(server, {
        "max-players": "12",
        "difficulty": "hard",
        "gamemode": "creative",
        "enable-command-block": "true",
        "hardcore": "true",
        "motd": "My server",
        # Advanced keys are left to the Configuration editor.
        "pvp": "false",
        "spawn-protection": "3",
    })
    page = open_page(qtbot, server, events)
    try:
        rows = page.setting_rows
        assert list(rows) == [
            "max-players", "difficulty", "gamemode", "enable-command-block",
            "hardcore", "motd",
        ]
        assert rows["max-players"].value() == 12
        assert rows["difficulty"].value() == "hard"
        assert rows["gamemode"].widget.currentData() == "creative"
        assert rows["enable-command-block"].value() is True
        assert rows["hardcore"].value() is True
        assert rows["motd"].value() == "My server"
        assert rows["motd"].widget.toolTip() == config_help.description(
            "server.properties", "motd")
    finally:
        page.dispose()


def test_save_writes_only_changed_key_and_keeps_sm_signature(qtbot, bridge, server, events):
    write_properties(server, {
        "hardcore": "true",
        "motd": "Keep me",
        "custom.key": "untouched",
    })
    page = open_page(qtbot, server, events)
    try:
        row = page.setting_rows["hardcore"]
        assert row.value() is True
        row.widget.setChecked(False)
        assert row.is_changed()
        assert page.properties_note.isVisible()

        with mock.patch.object(sm, "update_server") as update:
            page.save()
            qtbot.waitUntil(lambda: update.called, timeout=2000)
        assert update.call_args.args == (server, "Test", 2, None, None, None, None)

        data = server.read_properties()
        assert data["hardcore"] == "false"
        assert data["motd"] == "Keep me"
        assert data["custom.key"] == "untouched"
        assert not row.is_changed()
        assert not page.properties_note.isVisible()
    finally:
        page.dispose()


def test_save_skips_missing_properties_file(qtbot, bridge, server, events):
    page = open_page(qtbot, server, events)
    try:
        page.setting_rows["hardcore"].widget.setChecked(False)
        with mock.patch.object(sm, "update_server") as update:
            page.save()
            qtbot.waitUntil(lambda: update.called, timeout=2000)
        assert not (server.path / "server.properties").exists()
    finally:
        page.dispose()


def test_legacy_update_server_arguments_are_unchanged(qtbot, bridge, server, events):
    page = open_page(qtbot, server, events)
    try:
        page.name.widget.setText("Renamed")
        page.ram.setValue(1)
        page.auto_backup.setCurrentIndex(page.auto_backup.findData("on_stop"))
        with mock.patch.object(sm, "update_server") as update:
            page.save()
            qtbot.waitUntil(lambda: update.called, timeout=2000)
        assert update.call_args.args == (server, "Renamed", 1, "on_stop", None, None, None)
    finally:
        page.dispose()


def test_legacy_version_save_arguments_are_unchanged(qtbot, bridge, server, events):
    page = open_page(qtbot, server, events)
    try:
        with mock.patch.object(sm, "save_server_settings", new=mock.AsyncMock()) as save:
            page._apply("1.20.1")  # pylint: disable=protected-access
            qtbot.waitUntil(lambda: save.await_count == 1, timeout=2000)
        assert save.call_args.args == (server, "Test", 2, "1.20.1", None, None, None, None)
    finally:
        page.dispose()


def test_discord_token_is_masked_and_saved_encrypted(
        qtbot, bridge, server, events, tmp_path, monkeypatch):
    prefs = ServerPrefs(tmp_path / "prefs.json")
    monkeypatch.setattr(sm, "prefs", prefs)
    monkeypatch.setattr(secure_store, "_default_key_path", lambda: tmp_path / ".secret.key")
    page = open_page(qtbot, server, events)
    try:
        assert page.discord_token.echoMode() == QLineEdit.EchoMode.Password
        page.discord_token.setText("discord-secret")
        with mock.patch.object(sm, "update_server") as update, \
                mock.patch.object(discord_bot.manager, "reload", new=mock.AsyncMock()):
            page.save()
            qtbot.waitUntil(lambda: update.called, timeout=2000)

        blob = prefs.get(server.id, discord_bot.TOKEN_PREF)
        assert blob and "discord-secret" not in blob
        assert discord_bot.get_token(server) == "discord-secret"
    finally:
        page.dispose()


def test_confirm_checkmark_saves_the_token_and_starts_the_bot(
        qtbot, bridge, server, events, tmp_path, monkeypatch):
    prefs = ServerPrefs(tmp_path / "prefs.json")
    monkeypatch.setattr(sm, "prefs", prefs)
    monkeypatch.setattr(secure_store, "_default_key_path", lambda: tmp_path / ".secret.key")
    token = "MTIzNDU2Nzg5MDEyMzQ1Njc4.GaBcDe.abcdefghijklmnopqrstuvwxyz"
    page = open_page(qtbot, server, events)
    try:
        page.discord_token.setText(token)
        with mock.patch.object(
                discord_bot.manager, "reload", new=mock.AsyncMock()) as reload:
            page._confirm_discord_token()  # pylint: disable=protected-access
            qtbot.waitUntil(lambda: reload.await_count == 1, timeout=2000)

        assert discord_bot.get_token(server) == token
        assert page._saved_discord_token == token  # pylint: disable=protected-access
        assert page.discord_token.isReadOnly()

        page._edit_discord_token()  # pylint: disable=protected-access
        page.discord_token.setText("not-a-token")
        page._confirm_discord_token()  # pylint: disable=protected-access
        assert discord_bot.get_token(server) == token
        assert "token" in page.discord_status.text().lower()
    finally:
        page.dispose()


def test_control_password_uses_the_pencil_and_checkmark_pattern(
        qtbot, bridge, server, events, tmp_path, monkeypatch):
    prefs = ServerPrefs(tmp_path / "prefs.json")
    monkeypatch.setattr(sm, "prefs", prefs)
    monkeypatch.setattr(secure_store, "_default_key_path", lambda: tmp_path / ".secret.key")
    discord_bot.set_password(server, "1234")
    page = open_page(qtbot, server, events)
    try:
        assert page.control_password.isReadOnly()
        assert page.edit_password.isVisible()
        assert not page.confirm_password.isVisible()

        page._edit_control_password()  # pylint: disable=protected-access
        assert not page.control_password.isReadOnly()
        assert page.confirm_password.isVisible()
        page.control_password.setText("6767")
        page._confirm_control_password()  # pylint: disable=protected-access

        assert discord_bot.get_password(server) == "6767"
        assert page.control_password.isReadOnly()

        page._edit_control_password()  # pylint: disable=protected-access
        page.control_password.setText("12")
        page._confirm_control_password()  # pylint: disable=protected-access
        assert discord_bot.get_password(server) == "6767"
        assert "4 digit" in page.discord_status.text().lower()
    finally:
        page.dispose()
