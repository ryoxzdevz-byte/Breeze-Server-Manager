import gc
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest
from PySide6.QtCore import QSize, SIGNAL, Qt
from PySide6.QtWidgets import QLabel, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from mcsc import Backup, BackupKind, ResourceUsage, ServerState, ServerType

from mcsc_gui.core import config_autofix
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.server_prefs import ServerPrefs
from mcsc_gui.ui.dialogs.change_server_version import ChangeServerVersionDialog
from mcsc_gui.ui.dialogs.restore_backup import RestoreBackupDialog
from mcsc_gui.ui.navigator import (
    BACKUPS,
    CONFIGURATION,
    CONSOLE,
    DASHBOARD,
    EDITOR,
    GUIDED_CONFIG,
    INSTALLED,
    LOGS,
    MOD_CONFIG,
    MODS,
    PLAYERS,
    PLUGINS,
    SERVER,
    SERVER_LOGS,
    SERVER_SETTINGS,
    WHITELIST,
    Navigator,
    Route,
    section_of,
)
from mcsc_gui.ui.pages.logs_page import LogsPage
from mcsc_gui.ui.pages.server_addons import (
    ServerInstalledPage,
    ServerModsPage,
    ServerPluginsPage,
)
from mcsc_gui.ui.pages.server_backups import ServerBackupsPage
from mcsc_gui.ui.pages.server_configuration import ServerConfigurationPage
from mcsc_gui.ui.pages.server_console import ServerConsolePage
from mcsc_gui.ui.pages.guided_config import ServerGuidedConfigPage
from mcsc_gui.ui.pages.server_logs import ServerLogsPage
from mcsc_gui.ui.pages.server_overview import ServerOverviewPage
from mcsc_gui.ui.pages.server_players import ServerPlayersPage
from mcsc_gui.ui.pages.server_settings import ServerSettingsPage
from mcsc_gui.ui.pages.server_whitelist import ServerWhitelistPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.usage import UsageHistory
from mcsc_gui.ui.widgets.sidebar import Sidebar


def make_backup(server, kind=BackupKind.MANUAL, day=20):
    return Backup(path=Path(f"/backups/{server.id}/202611{day}-101500_{kind}.zip"),
                  server_id=server.id, kind=kind,
                  created_at=datetime(2026, 11, day, 10, 15, tzinfo=UTC), version="1.21.4",
                  server_type=ServerType.PAPER, size_bytes=5 * 1024 * 1024)


@pytest.fixture
def prefs(tmp_path):
    with mock.patch.object(sm, "prefs", ServerPrefs(tmp_path / "prefs.json")) as p, \
            mock.patch.object(sm, "_settings", lambda: {}):
        yield p


@pytest.fixture
def events():
    e = ServerEvents(track_registry=False)
    yield e
    e.close()


@pytest.fixture
def server(make_server, events, prefs):
    s = make_server()
    events.attach(s)
    return s


def open_page(qtbot, page):
    qtbot.addWidget(page)
    page.resize(1100, 760)
    page.show()
    return page


# --------------------------------------------------------------- navigation


def test_sections_are_siblings_and_the_editor_is_pushed(qtbot):
    stack = QStackedWidget()
    qtbot.addWidget(stack)
    navigator = Navigator(stack, QWidget(), lambda route: QWidget(), animate=False)
    navigator.to_server("s")
    navigator.to_section("s", BACKUPS)
    navigator.to_section("s", CONFIGURATION)
    assert navigator.history == [Route(DASHBOARD), Route(CONFIGURATION, ("s",))]
    navigator.to_editor("s", "server.properties")
    navigator.back()
    assert navigator.current_route == Route(CONFIGURATION, ("s",))
    navigator.back()
    assert navigator.current_route == Route(DASHBOARD)
    with pytest.raises(ValueError):
        navigator.to_section("s", EDITOR)


def test_section_of():
    assert section_of(Route(SERVER, ("s",))) == SERVER
    assert section_of(Route(EDITOR, ("s", "x"))) == CONFIGURATION
    for section in (GUIDED_CONFIG, MODS, PLUGINS, INSTALLED, MOD_CONFIG,
                    PLAYERS, WHITELIST):
        assert section_of(Route(section, ("s",))) == section
    assert section_of(Route(SERVER_LOGS, ("s",))) == SERVER_LOGS
    assert section_of(Route(DASHBOARD)) is None
    assert section_of(Route(LOGS)) is None  # app logs are not a server section
    assert section_of(Route("addons", ("s",))) is None


def test_logs_route_is_not_a_server_section(qtbot):
    stack = QStackedWidget()
    qtbot.addWidget(stack)
    navigator = Navigator(stack, QWidget(), lambda route: QWidget(), animate=False)
    navigator.to_logs()
    assert navigator.current_route == Route(LOGS)
    navigator.back()
    assert navigator.current_route == Route(DASHBOARD)


def test_header_auto_fix_button_follows_state(qtbot, server, events):
    page = open_page(qtbot, ServerConsolePage(server, events))
    try:
        fix_button = page.header.auto_fix_button
        assert fix_button.isEnabled()
        assert "latest log" in fix_button.toolTip()
        with qtbot.waitSignal(events.state_changed, timeout=1000):
            server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
        assert not fix_button.isEnabled()
        assert "Stop the server" in fix_button.toolTip()
    finally:
        page.dispose()


def test_header_auto_fix_button_reads_console_and_reports_result(
        qtbot, bridge, server, events, monkeypatch):
    page = open_page(qtbot, ServerConsolePage(server, events))
    report = config_autofix.Report(fixes=(config_autofix.Fix("file.yml", "Fixed"),))
    seen = []
    monkeypatch.setattr(
        sm, "auto_fix_server",
        mock.AsyncMock(side_effect=lambda target, lines: seen.append((target, list(lines)))
                       or report))
    try:
        page.header.auto_fix_button.click()
        qtbot.waitUntil(lambda: len(seen) == 1, timeout=2000)
        assert seen == [(server, list(server.output))]
    finally:
        page.dispose()


def test_opening_a_page_always_resets_scroll_to_top(qtbot):
    """The dashboard and cached pages are reused, so their offset must be reset."""
    def build(_route):
        page = QWidget()
        page_layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        inner = QVBoxLayout(content)
        for _ in range(60):
            inner.addWidget(QLabel("row"))
        scroll.setWidget(content)
        page_layout.addWidget(scroll)
        return page

    stack = QStackedWidget()
    qtbot.addWidget(stack)
    dashboard = build(Route(DASHBOARD))
    navigator = Navigator(stack, dashboard, build, animate=False)
    navigator.to_dashboard()
    area = dashboard.findChild(QScrollArea)
    area.verticalScrollBar().setRange(0, 1000)
    area.verticalScrollBar().setValue(640)
    assert area.verticalScrollBar().value() == 640

    navigator.to_section("s", PLUGINS)
    navigator.to_dashboard()
    assert stack.currentWidget() is dashboard
    assert dashboard.findChild(QScrollArea).verticalScrollBar().value() == 0


def receivers(events: ServerEvents) -> int:
    return sum(events.receivers(SIGNAL(sig)) for sig in (
        "output_lines(QString,QVariantList)", "state_changed(QString,QString,QString)",
        "busy_changed(QString)", "backups_changed(QString)", "server_updated(QString)"))


def test_switching_sections_50_times_leaves_no_listeners(qtbot, server, events):
    """SC-004: entering/leaving server pages doesn't leak listeners or pages."""
    pages = {SERVER: lambda: ServerOverviewPage(server, events, history=UsageHistory(),
                                                backups=lambda _s: []),
             CONSOLE: lambda: ServerConsolePage(server, events),
             BACKUPS: lambda: ServerBackupsPage(server, events, backups=lambda _s: [])}
    stack = QStackedWidget()
    qtbot.addWidget(stack)
    navigator = Navigator(stack, QWidget(), lambda route: pages[route.kind](), animate=False)
    baseline = receivers(events)
    for _ in range(50):
        for section in pages:
            navigator.to_section(server.id, section)
        navigator.to_dashboard()
    qtbot.wait(10)
    gc.collect()
    assert receivers(events) == baseline
    assert stack.count() == 1
    assert len(server._output_listeners) == 1  # pylint: disable=protected-access


# ------------------------------------------------------------------ sidebar


def test_sidebar_switches_between_app_and_server_menu(qtbot, server):
    sidebar = Sidebar()
    qtbot.addWidget(sidebar)
    assert not sidebar.showing_server
    sidebar.show_server(server, BACKUPS)
    assert sidebar.showing_server
    assert sidebar.server_name.text() == "Test"
    assert sidebar.section_buttons[BACKUPS].isChecked()
    assert not sidebar.section_buttons[SERVER].isChecked()
    assert list(sidebar.section_buttons) == [
        SERVER, CONSOLE, GUIDED_CONFIG, CONFIGURATION, MODS, PLUGINS, INSTALLED,
        MOD_CONFIG, PLAYERS, WHITELIST, BACKUPS, SERVER_LOGS, SERVER_SETTINGS,
    ]
    # The Whitelist tab is conditional, between Players and Backups.
    assert sidebar.section_buttons[WHITELIST].isHidden()

    with qtbot.waitSignal(sidebar.section_clicked) as blocker:
        sidebar.section_buttons[CONSOLE].click()
    assert blocker.args == [server.id, CONSOLE]
    assert not sidebar.section_buttons[CONSOLE].isChecked()  # until the page changes

    server._state = ServerState.RUNNING  # pylint: disable=protected-access
    sidebar.refresh_server("other")
    assert sidebar.server_badge.state is ServerState.STOPPED
    sidebar.refresh_server(server.id)
    assert sidebar.server_badge.state is ServerState.RUNNING

    sidebar.show_app_menu()
    assert not sidebar.showing_server and sidebar.server is None
    # App logs live in App Settings, not in the home menu.
    assert not hasattr(sidebar, "logs_button")


# ----------------------------------------------------------------- overview


def test_overview_shows_command_logs_resources_and_backups(qtbot, server, events):
    server.output.extend(["old 1", "old 2"])
    backups = [make_backup(server, day=d) for d in (20, 19, 18, 17)]
    page = open_page(qtbot, ServerOverviewPage(server, events, history=UsageHistory(),
                                               backups=lambda _s: backups))
    try:
        assert page.logs.line_count() == 2
        assert not page.logs.input.isHidden()  # commands can be typed in the overview
        assert not page.logs.input.isEnabled()  # disabled while the server is stopped
        assert len(page.recent_backups.lines) == 3
        assert page.all_backups_button.text() == "All backups (4)"
        assert page.address_label.text().endswith(":25565")
        assert page.backup_button.isEnabled()  # stopped: can back up

        with qtbot.waitSignal(events.state_changed, timeout=1000):
            server._set_state(ServerState.STARTING)  # pylint: disable=protected-access
        assert page.logs.line_count() == 0
        assert not page.backup_button.isEnabled()
        server._notify(server._output_listeners, "hello")  # pylint: disable=protected-access
        qtbot.waitUntil(lambda: page.logs.log.toPlainText() == "hello", timeout=1000)

        server.monitor.usage = ResourceUsage(ram_mb=512, cpu_percent=12.5)
        page._sample_usage()  # pylint: disable=protected-access
        assert page.ram_tile.value_label.text() == "512 MB"
        assert page.cpu_tile.value_label.text() == "12.5 %"

        with qtbot.waitSignal(page.section_requested) as blocker:
            page.all_backups_button.click()
        assert blocker.args == [server.id, BACKUPS]
    finally:
        page.dispose()


def test_overview_config_files_open_the_editor(qtbot, server, events):
    page = open_page(qtbot, ServerOverviewPage(server, events, history=UsageHistory(),
                                               backups=lambda _s: []))
    try:
        assert list(page.file_buttons) == ["server.properties"]
        assert not page.file_buttons["server.properties"].isEnabled()  # before the first start
        (server.server_dir / "server.properties").write_text("motd=x\n", encoding="utf-8")
        page.refresh()
        with qtbot.waitSignal(page.edit_file_requested) as blocker:
            page.file_buttons["server.properties"].click()
        assert blocker.args == [server.id, "server.properties"]
    finally:
        page.dispose()


# ------------------------------------------------------------------ console


def test_console_page_sends_commands_while_running(qtbot, bridge, server, events):
    page = open_page(qtbot, ServerConsolePage(server, events))
    try:
        assert not page.console.input.isEnabled()
        with qtbot.waitSignal(events.state_changed, timeout=1000):
            server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
        assert page.console.input.isEnabled()
        with mock.patch.object(sm, "send_command", new=mock.AsyncMock()) as send:
            page.console.command_submitted.emit("say hi")
            qtbot.waitUntil(lambda: send.await_count == 1, timeout=2000)
        assert send.call_args.args == (server, "say hi")
        assert page.page_title() == "Test · Console"
    finally:
        page.dispose()


# ------------------------------------------------------------ configuration


def test_configuration_lists_the_files(qtbot, server, events):
    page = open_page(qtbot, ServerConfigurationPage(server, events))
    try:
        row = page.rows["server.properties"]
        assert not row.edit_button.isEnabled() and not row.hint_label.isHidden()
        (server.server_dir / "server.properties").write_text("motd=x\n", encoding="utf-8")
        (server.server_dir / "spigot.yml").write_text("a: 1\n", encoding="utf-8")
        page.refresh()
        # Fork-specific files are visible before the first start (disabled), so
        # users can see which configs their server type supports.
        assert list(page.rows) == list(server.CONFIG_FILES)
        assert page.rows["server.properties"].edit_button.isEnabled()
        assert not page.rows["paper.yml"].edit_button.isEnabled()
        assert page.rows["spigot.yml"].edit_button.isEnabled()
        with qtbot.waitSignal(page.edit_file_requested) as blocker:
            page.rows["spigot.yml"].edit_button.click()
        assert blocker.args == [server.id, "spigot.yml"]
    finally:
        page.dispose()


# ------------------------------------------------------------------ backups


@pytest.fixture
def backups_page(qtbot, server, events):
    backups = [make_backup(server), make_backup(server, BackupKind.AUTOMATIC, day=19)]
    page = open_page(qtbot, ServerBackupsPage(server, events, backups=lambda _s: backups))
    yield page, backups
    page.dispose()


def test_backups_page_lists_and_reloads(backups_page, server, events):
    page, backups = backups_page
    rows = page.table.rows
    assert [r.backup for r in rows] == backups
    assert rows[0].kind_label.text() == "Manual"
    assert rows[0].size_label.text() == "5.0 MB"
    assert page.policy_label.text() == "Never"
    backups.clear()
    events.backups_changed.emit("other")
    assert len(page.table.rows) == 2
    events.backups_changed.emit(server.id)
    assert page.table.rows == [] and not page.table.empty_state.isHidden()
    assert page.table.header.isHidden()  # no column titles over an empty table


def test_backups_page_follows_state_and_busy(qtbot, backups_page, server, events):
    page, _backups = backups_page
    with qtbot.waitSignal(events.state_changed, timeout=1000):
        server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
    row = page.table.rows[0]
    assert not page.backup_button.isEnabled()
    assert not row.restore_button.isEnabled()
    assert "Stop the server" in row.restore_button.toolTip()
    assert row.delete_button.isEnabled()

    server._state = ServerState.STOPPED  # pylint: disable=protected-access
    sm._operations[server.id] = "backup"  # pylint: disable=protected-access
    try:
        events.busy_changed.emit(server.id)
        assert page.header.badge.text == "Backing up…"
        assert not page.header.start_button.isEnabled()
        assert not row.delete_button.isEnabled()
    finally:
        sm._operations.clear()  # pylint: disable=protected-access
    events.busy_changed.emit(server.id)
    assert page.backup_button.isEnabled() and row.restore_button.isEnabled()


def test_backups_page_actions(qtbot, bridge, backups_page, server):
    page, backups = backups_page
    with mock.patch.object(sm, "backup_server", new=mock.AsyncMock()) as backup, \
            mock.patch.object(sm, "restore_backup", new=mock.AsyncMock()) as restore:
        page.backup_button.click()
        qtbot.waitUntil(lambda: backup.await_count == 1, timeout=2000)
        page.table.rows[1].restore_button.click()
        dialog = page.window().findChild(RestoreBackupDialog)
        dialog.confirm_button.click()
        qtbot.waitUntil(lambda: restore.await_count == 1, timeout=2000)
    assert backup.call_args.args == (server,)
    assert restore.call_args.args == (server, backups[1])
    with qtbot.waitSignal(page.section_requested) as blocker:
        page.change_button.click()
    assert blocker.args == [server.id, SERVER_SETTINGS]


# ----------------------------------------------------------------- settings


def test_settings_page_saves_name_ram_and_policy(qtbot, bridge, server, events):
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        assert page.auto_backup.currentData() == "default"
        assert "Never" in page.auto_backup.currentText()  # shows the app default
        page.name.widget.setText("Renamed")
        page.ram.setValue(1)
        page.auto_backup.setCurrentIndex(page.auto_backup.findData("on_stop"))
        with mock.patch.object(sm.manager, "save"):
            page.save()
            qtbot.waitUntil(lambda: server.config.name == "Renamed", timeout=2000)
        assert server.config.ram_gb == 1
        assert sm.server_backup_policy(server) == "on_stop"

        page.name.widget.setText(" ")
        page.save()
        assert page.name.error == "Server name can't be empty"
    finally:
        page.dispose()


def test_settings_page_saves_auto_start(qtbot, bridge, server, events):
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        assert not page.auto_start.isChecked()
        page.auto_start.setChecked(True)
        with mock.patch.object(sm.manager, "save"):
            page.save()
            qtbot.waitUntil(lambda: sm.server_auto_start(server), timeout=2000)
    finally:
        page.dispose()
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        assert page.auto_start.isChecked()
    finally:
        page.dispose()


def test_settings_page_changes_version_only_when_stopped(
        qtbot, bridge, server, events, monkeypatch):
    monkeypatch.setattr(sm, "get_versions", lambda _t: ["1.21.4", "1.20.1"])
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        qtbot.waitUntil(lambda: page.version_combo.isEnabled(), timeout=2000)
        assert page.version == "1.21.4"

        server._state = ServerState.RUNNING  # pylint: disable=protected-access
        page.refresh()
        assert not page.version_combo.isEnabled()
        server._state = ServerState.STOPPED  # pylint: disable=protected-access
        page.refresh()
        assert page.version_combo.isEnabled()

        page.version_combo.setCurrentText("1.20.1")
        with mock.patch.object(sm, "save_server_settings", new=mock.AsyncMock()) as save:
            page.save()
            dialog = page.findChild(ChangeServerVersionDialog)
            assert dialog is not None
            dialog.confirm_button.click()
            qtbot.waitUntil(lambda: save.await_count == 1, timeout=2000)
        assert save.call_args.args == (server, "Test", 2, "1.20.1", None, None, None, None)
    finally:
        page.dispose()


def test_settings_page_keeps_ram_above_system_total(qtbot, server, events):
    server.config.ram_gb = 4096
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        assert page.ram.maximum() == 4096 and page.ram.value() == 4096
        assert not page.eula.isEnabled()
    finally:
        page.dispose()


def test_settings_page_export_and_delete(qtbot, bridge, server, events):
    page = open_page(qtbot, ServerSettingsPage(
        server, events, choose_export_path=lambda _p, _s: "out.zip"))
    try:
        with mock.patch.object(sm, "export_server", new=mock.AsyncMock()) as export:
            page.export_button.click()
            qtbot.waitUntil(lambda: export.await_count == 1, timeout=2000)
        assert export.call_args.args == (server, "out.zip")
        with qtbot.waitSignal(page.delete_requested) as blocker:
            page.delete_button.click()
        assert blocker.args == [server.id]

        server._state = ServerState.RUNNING  # pylint: disable=protected-access
        page.refresh()
        assert not page.export_button.isEnabled()
        assert page.delete_button.isEnabled()  # the dialog explains it must be stopped
    finally:
        page.dispose()


def test_settings_page_clone(qtbot, server, events):
    page = open_page(qtbot, ServerSettingsPage(server, events))
    try:
        assert page.clone_button.isEnabled()
        with qtbot.waitSignal(page.clone_requested) as blocker:
            page.clone_button.click()
        assert blocker.args == [server.id]

        server._state = ServerState.RUNNING  # pylint: disable=protected-access
        page.refresh()
        assert not page.clone_button.isEnabled()
        assert page.clone_button.toolTip() == "Stop the server to clone it"
    finally:
        page.dispose()


def test_page_title_follows_renames(qtbot, server, events):
    page = open_page(qtbot, ServerBackupsPage(server, events, backups=lambda _s: []))
    try:
        server.config.name = "New name"
        with qtbot.waitSignal(page.title_changed) as blocker:
            events.server_updated.emit(server.id)
        assert blocker.args == ["New name · Backups"]
        assert page.header.name_label.text() == "New name"
    finally:
        page.dispose()


# -------------------------------------------------------------- main window


def test_main_window_sidebar_follows_server_pages(qtbot, bridge, tmp_path, make_server, prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    server = manager.register(make_server().config)
    events = ServerEvents(track_registry=False)
    events.attach(server)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        try:
            assert not window.sidebar.showing_server
            window.navigator.to_server(server.id)
            assert isinstance(window.navigator.current_page, ServerOverviewPage)
            assert window.sidebar.showing_server
            assert window.sidebar.section_buttons[SERVER].isChecked()

            window.sidebar.section_buttons[BACKUPS].click()
            assert isinstance(window.navigator.current_page, ServerBackupsPage)
            assert window.sidebar.section_buttons[BACKUPS].isChecked()
            assert window.title_bar.title_label.text() == "Test · Backups"

            for section, page_class, title in (
                (GUIDED_CONFIG, ServerGuidedConfigPage, "Test · Config editor"),
                (MODS, ServerModsPage, "Test · Mods"),
                (PLUGINS, ServerPluginsPage, "Test · Plugins"),
                (INSTALLED, ServerInstalledPage, "Test · Installed"),
                (PLAYERS, ServerPlayersPage, "Test · Players"),
            ):
                with mock.patch(
                    "mcsc_gui.ui.pages.server_addons.modrinth.popular", return_value=[]
                ):
                    window.sidebar.section_buttons[section].click()
                assert isinstance(window.navigator.current_page, page_class)
                assert window.sidebar.section_buttons[section].isChecked()
                assert window.title_bar.title_label.text() == title

            window.navigator.to_editor(server.id, "server.properties")
            assert window.sidebar.section_buttons[CONFIGURATION].isChecked()

            # Server Logs is a server tab, between Backups and Settings, and
            # shows only this server's files.
            (server.server_dir / "logs").mkdir(parents=True, exist_ok=True)
            (server.server_dir / "logs" / "latest.log").write_text("server line\n",
                                                                   encoding="utf-8")
            window.sidebar.section_buttons[SERVER_LOGS].click()
            assert isinstance(window.navigator.current_page, ServerLogsPage)
            assert window.sidebar.section_buttons[SERVER_LOGS].isChecked()
            assert window.title_bar.title_label.text() == "Test · Logs"
            assert [item.name for item in window.navigator.current_page.browser.files] == [
                "latest.log"]

            window.sidebar.back_button.click()
            assert window.navigator.current_route == Route(DASHBOARD)
            assert not window.sidebar.showing_server

            # App-wide Breeze logs are reached from App Settings instead.
            from mcsc_gui.ui.dialogs.app_settings import AppSettingsDialog  # noqa: PLC0415
            window.sidebar.settings_button.click()
            [dialog] = [d for d in window.findChildren(AppSettingsDialog)]
            with qtbot.waitSignal(dialog.app_logs_requested):
                dialog.app_logs_button.click()
            assert isinstance(window.navigator.current_page, LogsPage)
            assert window.title_bar.title_label.text() == "Logs"
            window.navigator.back()
            assert window.navigator.current_route == Route(DASHBOARD)
        finally:
            events.close()


def test_whitelist_tab_follows_the_whitelist_property(
        qtbot, bridge, tmp_path, make_server, prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.core import player_records  # pylint: disable=import-outside-toplevel
    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    server = manager.register(make_server().config)
    (server.server_dir / "server.properties").write_text("whitelist=false\n",
                                                          encoding="utf-8")
    events = ServerEvents(track_registry=False)
    events.attach(server)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        try:
            window.navigator.to_server(server.id)
            button = window.sidebar.section_buttons[WHITELIST]
            assert button.isHidden()

            player_records.set_whitelist_enabled(server, True)
            events.config_changed.emit(server.id)
            assert not button.isHidden()
            button.click()
            assert isinstance(window.navigator.current_page, ServerWhitelistPage)

            # Turning the property off while on that tab moves back to Players.
            player_records.set_whitelist_enabled(server, False)
            events.config_changed.emit(server.id)
            assert button.isHidden()
            assert isinstance(window.navigator.current_page, ServerPlayersPage)
        finally:
            events.close()


def test_main_window_dashboard_menu_and_clone(qtbot, bridge, tmp_path, make_server, prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.ui.dialogs.clone_server import CloneServerDialog  # pylint: disable=import-outside-toplevel
    from mcsc_gui.ui.dialogs.delete_server import DeleteServerDialog  # pylint: disable=import-outside-toplevel
    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    server = manager.register(make_server().config)
    events = ServerEvents(track_registry=False)
    events.attach(server)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        try:
            window.dashboard.edit_server.emit(server.id)
            assert window.navigator.current_route == Route(SERVER_SETTINGS, (server.id,))
            window.navigator.to_dashboard()

            window.dashboard.delete_server.emit(server.id)
            dialogs = window.findChildren(DeleteServerDialog)
            assert len(dialogs) == 1 and dialogs[0].server is server
            dialogs[0].reject()

            window.dashboard.clone_server.emit(server.id)
            dialogs = window.findChildren(CloneServerDialog)
            assert len(dialogs) == 1 and dialogs[0].server is server
            dialog = dialogs[0]
            # The source disappears: the dialog closes
            with qtbot.waitSignal(dialog.closed, timeout=2000):
                events.server_removed.emit(server.id)

            window.dashboard.clone_server.emit("missing")  # ignored
        finally:
            events.close()


def test_main_window_switches_language_without_restart(qtbot, bridge, tmp_path, make_server,
                                                       prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.core.translations import current_language  # pylint: disable=import-outside-toplevel
    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    server = manager.register(make_server().config)
    events = ServerEvents(track_registry=False)
    events.attach(server)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        try:
            window.navigator.to_section(server.id, BACKUPS)
            old_sidebar = window.sidebar
            assert window.sidebar.settings_button.text() == "App Settings"

            with qtbot.waitSignal(window.ui_rebuilt):
                window.apply_settings({"language": "it", "native_title_bar": True})

            assert current_language() == "it"
            assert window.sidebar is not old_sidebar
            assert window.sidebar.settings_button.text() == "Impostazioni App"
            # Same page, in the new language
            assert window.navigator.current_route == Route(BACKUPS, (server.id,))
            assert isinstance(window.navigator.current_page, ServerBackupsPage)
            assert window.sidebar.section_buttons[BACKUPS].isChecked()
            assert window.title_bar.title_label.text() == "Test · Backup"
            window.navigator.back()
            assert window.navigator.current_route == Route(DASHBOARD)

            # Nothing changed: no rebuild
            sidebar = window.sidebar
            window.apply_settings({"language": "it", "native_title_bar": True})
            assert window.sidebar is sidebar
        finally:
            events.close()


def test_main_window_rebuild_waits_for_unsaved_changes(qtbot, bridge, tmp_path, make_server,
                                                       prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    server = manager.register(make_server().config)
    events = ServerEvents(track_registry=False)
    events.attach(server)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        try:
            window.navigator.to_section(server.id, CONFIGURATION)
            window.navigator.to_editor(server.id, "server.properties")
            editor = window.navigator.current_page
            editor._set_dirty(True)  # pylint: disable=protected-access
            sidebar = window.sidebar

            window.apply_settings({"language": "it"})
            # The unsaved changes stay on screen
            assert window.sidebar is sidebar
            assert window.navigator.current_page is editor

            editor._set_dirty(False)  # pylint: disable=protected-access
            with qtbot.waitSignal(window.ui_rebuilt, timeout=2000):
                window.navigator.back()
            assert window.sidebar.settings_button.text() == "Impostazioni App"
            assert window.navigator.current_route == Route(CONFIGURATION, (server.id,))
        finally:
            events.close()


def test_main_window_switches_title_bar_without_restart(qtbot, bridge, tmp_path, prefs):
    from mcsc import ServerManager  # pylint: disable=import-outside-toplevel

    from mcsc_gui.ui.main_window import MainWindow  # pylint: disable=import-outside-toplevel

    manager = ServerManager(tmp_path / "servers", tmp_path / "servers.json",
                            backups_dir=tmp_path / "backups")
    events = ServerEvents(track_registry=False)
    with mock.patch.object(sm, "manager", manager):
        window = MainWindow(events, bridge, native_title_bar=True)
        qtbot.addWidget(window)
        window.show()
        try:
            assert not window.title_bar.close_button.isVisibleTo(window)
            assert window.minimumSize() == window.maximumSize() == QSize(1240, 660)
            assert not window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
            assert window.title_bar.maximize_button.isHidden()
            window.toggle_maximized()
            assert not window.isMaximized()
            window.apply_settings({"native_title_bar": False})
            assert window.isVisible()
            assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
            assert not window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
            assert window.title_bar.maximize_button.isHidden()
            assert window.title_bar.close_button.isVisibleTo(window)
            assert window.size() == QSize(1240, 660)
        finally:
            events.close()
