"""Overview page: writable console input and CraftIP offline guidance."""

from unittest import mock

import pytest
from mcsc import ServerState

from mcsc_gui.core import craftip
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core import user_settings
from mcsc_gui.core.server_prefs import ServerPrefs
from mcsc_gui.ui.pages.server_overview import ServerOverviewPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.usage import UsageHistory


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(user_settings, "USER_SETTINGS_PATH", str(tmp_path / "settings.json"))
    with mock.patch.object(sm, "prefs", ServerPrefs(tmp_path / "prefs.json")), \
            mock.patch.object(sm, "_settings", lambda: {}):
        yield


@pytest.fixture
def events():
    e = ServerEvents(track_registry=False)
    yield e
    e.close()


@pytest.fixture
def overview(qtbot, make_server, events, isolated_settings):
    server = make_server()
    events.attach(server)
    page = ServerOverviewPage(server, events, history=UsageHistory(), backups=lambda _s: [])
    qtbot.addWidget(page)
    page.resize(1100, 760)
    page.show()
    yield page, server
    page.dispose()


def test_overview_accepts_commands_only_while_the_server_is_active(qtbot, bridge, overview):
    page, server = overview
    assert not page.logs.input.isHidden()  # writable console, not a log viewer
    assert not page.logs.input.isEnabled()
    assert not page.logs.send_button.isEnabled()

    server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
    assert page.logs.input.isEnabled()
    assert page.logs.send_button.isEnabled()

    with mock.patch.object(sm, "send_command", new=mock.AsyncMock()) as send:
        page.logs.command_submitted.emit("say hi")
        qtbot.waitUntil(lambda: send.await_count == 1, timeout=2000)
    assert send.call_args.args == (server, "say hi")

    server._set_state(ServerState.STOPPED)  # pylint: disable=protected-access
    assert not page.logs.input.isEnabled()


def test_overview_explains_craftip_needs_a_running_server(qtbot, overview):
    page, server = overview
    craftip.configure_server(server, enabled=True)
    address = craftip.ensure_address(server)
    page.refresh()

    # The address stays visible and copyable even if nobody can connect to it
    # right now, so it can be shared before starting the server.
    assert page.craftip_address_label.text() == address
    assert page.craftip_copy_button.isEnabled()
    assert page.craftip_status_label.text() == (
        "Server not online. Start it before connecting.")
    assert page.craftip_online_mode_label.text() == (
        "Keep online mode on when the server is running for CraftIP.")

    server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
    assert page.craftip_copy_button.isEnabled()
    assert page.craftip_status_label.text() != (
        "Server not online. Start it before connecting.")
