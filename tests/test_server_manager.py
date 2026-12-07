import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mcsc import (
    BackupKind,
    EulaNotAcceptedError,
    ForgeServer,
    PaperServer,
    ServerConfig,
    ServerManager,
    ServerState,
    ServerType,
    VanillaServer,
    VersionCatalog,
)
from mcsc.exceptions import DownloadError, ServerRunningError

from mcsc_gui.core import config_autofix
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.notifier import NullNotifier, get_notifier, set_notifier


class CoreIsolationTests(unittest.TestCase):
    def test_core_imports_no_ui_toolkit(self):
        # Fresh interpreter: the test session itself may already have imported Qt.
        code = (
            "import sys\n"
            "import mcsc_gui.core.server_manager, mcsc_gui.core.migration\n"
            "import mcsc_gui.core.config_autofix, mcsc_gui.core.notifier\n"
            "import mcsc_gui.core.async_bridge\n"
            "import mcsc_gui.core.user_settings, mcsc_gui.core.logger\n"
            "bad = sorted({m.split('.')[0] for m in sys.modules} & {'nicegui', 'PySide6', 'webview'})\n"
            "print(','.join(bad))\n"
        )
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                check=True)
        self.assertEqual(result.stdout.strip(), "")


class LegacyRegistryTests(unittest.TestCase):
    """servers.json written by Breeze < 3 must load with the same layout the app uses."""

    def test_load_legacy_servers_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            servers_dir = Path(tmp) / "servers"
            registry = Path(tmp) / "config" / "servers.json"
            registry.parent.mkdir()
            legacy = {
                "a": {"name": "Vanilla", "version": "1.21.4", "jar_type": 0, "dedicated_ram": 3,
                      "address": "default", "port": 25565, "uuid": "a",
                      "folder_path": str(servers_dir / "a") + os.sep},  # trailing separator
                "b": {"name": "Paper", "version": "1.21.4", "jar_type": 1, "dedicated_ram": 4,
                      "address": "default", "port": 25566, "uuid": "b",
                      "folder_path": str(servers_dir / "b")},
                "c": {"name": "Forge", "version": "1.20.1-47.3.0", "jar_type": 2, "dedicated_ram": 6,
                      "address": "default", "port": 25567, "uuid": "c",
                      "folder_path": str(servers_dir / "c")},
            }
            registry.write_text(json.dumps(legacy), encoding="utf-8")

            manager = ServerManager(servers_dir, registry)
            manager.load()

            self.assertIsInstance(manager.get("a"), VanillaServer)
            self.assertIsInstance(manager.get("b"), PaperServer)
            self.assertIsInstance(manager.get("c"), ForgeServer)
            self.assertEqual(manager.get("a").config.ram_gb, 3)
            self.assertIsNone(manager.get("a").config.address)
            self.assertEqual(manager.get("a").path, servers_dir / "a")
            # Legacy Forge servers were installed in <folder>/server
            self.assertEqual(manager.get("c").server_dir, servers_dir / "c" / "server")


class HelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=4, id="abc",
                              path=Path(self.tmp.name))
        self.server = PaperServer(config)

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_label_covers_every_state(self):
        for state in ServerState:
            self.assertTrue(sm.status_label(state))

    def test_error_message_translates_library_errors(self):
        self.assertEqual(sm.error_message(EulaNotAcceptedError("x")), "EULA not accepted")
        self.assertEqual(sm.error_message(ValueError("plain")), "plain")

    def test_telemetry_details_has_legacy_keys_and_no_paths(self):
        details = sm.telemetry_details(self.server)
        self.assertEqual(details["uuid"], "abc")
        self.assertEqual(details["jar_type"], 1)
        self.assertEqual(details["dedicated_ram"], 4)
        self.assertNotIn("path", details)
        self.assertNotIn("folder_path", details)

    def test_buttons_follow_state(self):
        self.assertTrue(sm.can_start(self.server))
        self.assertFalse(sm.can_stop(self.server))
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        self.assertFalse(sm.can_start(self.server))
        self.assertTrue(sm.can_stop(self.server))

    def test_config_file_exists_rejects_paths_outside_server(self):
        self.assertFalse(sm.config_file_exists(self.server, "../outside.yml"))
        (Path(self.tmp.name) / "spigot.yml").write_text("a: 1\n", encoding="utf-8")
        self.assertTrue(sm.config_file_exists(self.server, "spigot.yml"))

    def test_get_versions_filters_unstable(self):
        catalog = VersionCatalog(data={ServerType.VANILLA: {
            "1.21.4": "u1", "1.20.1": "u2", "25w01a": "u3"}})
        with mock.patch.object(sm.manager, "catalog", catalog):
            self.assertEqual(sm.get_versions(0), ["1.21.4", "1.20.1"])


class NotifierTests(unittest.TestCase):
    def tearDown(self):
        set_notifier(None)

    def test_notify_error_goes_through_registered_notifier(self):
        received = []

        class Recorder:
            def info(self, message):
                received.append(("info", message))

            def success(self, message):
                received.append(("success", message))

            def error(self, message):
                received.append(("error", message))

        set_notifier(Recorder())
        sm.notify_error(EulaNotAcceptedError("x"))
        self.assertEqual(received, [("error", "EULA not accepted")])

    def test_default_notifier_is_null(self):
        set_notifier(None)
        self.assertIsInstance(get_notifier(), NullNotifier)
        get_notifier().error("logged only")


class RegistryCallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.manager = ServerManager(Path(self.tmp.name) / "servers",
                                     Path(self.tmp.name) / "servers.json")
        self.patch = mock.patch.object(sm, "manager", self.manager)
        self.patch.start()
        self.events = []
        self.callbacks = [
            lambda s: self.events.append(("added", s.id)),
            lambda s: self.events.append(("removed", s.id)),
            lambda s: self.events.append(("updated", s.id)),
        ]
        sm.on_server_added(self.callbacks[0])
        sm.on_server_removed(self.callbacks[1])
        sm.on_server_updated(self.callbacks[2])

    def tearDown(self):
        for callback in self.callbacks:
            sm.remove_callback(callback)
        self.patch.stop()
        sm._attached.clear()  # pylint: disable=protected-access
        self.tmp.cleanup()

    def test_register_update_delete_fire_callbacks(self):
        config = ServerConfig("A", "1.21.4", ServerType.VANILLA, id="x",
                              path=Path(self.tmp.name) / "servers" / "x")
        server = sm.register_server(config)
        sm.update_server(server, " Renamed ", 3)

        async def fake_send(event, details=None):
            pass

        with mock.patch.object(sm, "send_event_async", fake_send):
            asyncio.run(sm.delete_server(server, delete_files=False))

        self.assertEqual(self.events, [("added", "x"), ("updated", "x"), ("removed", "x")])
        self.assertEqual(server.config.name, "Renamed")
        self.assertEqual(server._state_listeners, [])  # pylint: disable=protected-access

    def test_failing_callback_doesnt_break_the_operation(self):
        def boom(_server):
            raise RuntimeError("boom")

        sm.on_server_added(boom)
        try:
            config = ServerConfig("A", "1.21.4", id="y", path=Path(self.tmp.name) / "y")
            sm.register_server(config)
        finally:
            sm.remove_callback(boom)
        self.assertIn(("added", "y"), self.events)


class CreateServerTests(unittest.TestCase):
    def test_create_validates_and_sends_telemetry(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = ServerManager(Path(tmp) / "servers")
            fake_server = PaperServer(ServerConfig("New", "1.21.4", ServerType.PAPER,
                                                   path=Path(tmp) / "x"))
            sent = []

            async def fake_send(event, details=None):
                sent.append(event)

            async def fake_create(*args, **kwargs):
                return fake_server

            with mock.patch.object(sm, "manager", manager), \
                    mock.patch.object(manager, "create_async", side_effect=fake_create) as create, \
                    mock.patch.object(sm, "send_event_async", fake_send):
                with self.assertRaises(ValueError):
                    asyncio.run(sm.create_server("  ", "1.21.4", 1, 2, True))

                server = asyncio.run(sm.create_server(" New ", "1.21.4", 1, 2, True))

            self.assertIs(server, fake_server)
            create.assert_called_once_with("New", "1.21.4", ServerType.PAPER,
                                           accept_eula=True, ram_gb=2)
            self.assertEqual(sent, ["server_create"])


class ChangeVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.manager = ServerManager(base / "servers", base / "servers.json",
                                     backups_dir=base / "backups")
        self.manager_patch = mock.patch.object(sm, "manager", self.manager)
        self.manager_patch.start()
        config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=2, id="ver",
                              path=base / "ver")
        self.server = self.manager.register(config)
        self.server.server_dir.mkdir(parents=True, exist_ok=True)
        (self.server.server_dir / "server.properties").write_text("motd=keep\n", encoding="utf-8")
        self.server.accept_eula()
        self.catalog = VersionCatalog(data={ServerType.PAPER: {
            "1.21.4": "https://cdn.test/old.jar", "1.20.1": "https://cdn.test/new.jar",
        }})
        self.events = []
        self.callback = lambda server: self.events.append(server.id)
        sm.on_server_updated(self.callback)

    def tearDown(self):
        sm.remove_callback(self.callback)
        self.manager_patch.stop()
        self.tmp.cleanup()

    def test_change_version_backs_up_reinstalls_and_keeps_config(self):
        installed = []

        def fake_install(url):
            installed.append(url)
            self.server.jar_path.write_bytes(b"new jar")

        async def fake_send(_event, _details=None):
            return None

        with mock.patch.object(self.manager, "catalog", self.catalog), \
                mock.patch.object(self.server, "install", fake_install), \
                mock.patch.object(sm, "send_event_async", fake_send):
            safety = asyncio.run(sm.change_server_version(self.server, "1.20.1"))

        self.assertEqual(safety.kind, BackupKind.BEFORE_UPGRADE)
        self.assertEqual(self.server.config.version, "1.20.1")
        self.assertEqual(installed, ["https://cdn.test/new.jar"])
        self.assertEqual((self.server.server_dir / "server.properties").read_text(
            encoding="utf-8"), "motd=keep\n")
        self.assertEqual([b.kind for b in self.manager.list_backups(self.server)],
                         [BackupKind.BEFORE_UPGRADE])
        self.assertEqual(self.events, ["ver"])

    def test_failed_install_rolls_back_the_stored_version(self):
        def broken_install(_url):
            raise DownloadError("boom")

        with mock.patch.object(self.manager, "catalog", self.catalog), \
                mock.patch.object(self.server, "install", broken_install):
            with self.assertRaises(DownloadError):
                asyncio.run(sm.change_server_version(self.server, "1.20.1"))

        self.assertEqual(self.server.config.version, "1.21.4")
        self.assertEqual((self.server.server_dir / "server.properties").read_text(
            encoding="utf-8"), "motd=keep\n")
        self.assertIsNone(sm.server_operation(self.server))

    def test_running_server_cannot_change_version(self):
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        with self.assertRaises(ServerRunningError):
            asyncio.run(sm.change_server_version(self.server, "1.20.1"))
        self.assertEqual(self.server.config.version, "1.21.4")


class AutoFixTests(unittest.TestCase):
    """The button runs on demand and only reinstalls files when the log asks for it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=2, id="fix",
                              path=Path(self.tmp.name))
        self.server = PaperServer(config)
        self.server.server_dir.mkdir(parents=True, exist_ok=True)
        (self.server.server_dir / "server.properties").write_text("motd=keep\n", encoding="utf-8")

    def tearDown(self):
        sm._operations.clear()  # pylint: disable=protected-access
        self.tmp.cleanup()

    def test_auto_fix_button_state_follows_server_and_busy_flags(self):
        self.assertTrue(sm.can_auto_fix(self.server))
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        self.assertFalse(sm.can_auto_fix(self.server))
        self.server._state = ServerState.STOPPED  # pylint: disable=protected-access
        sm._operations[self.server.id] = "backup"  # pylint: disable=protected-access
        self.assertFalse(sm.can_auto_fix(self.server))

    def test_auto_fix_server_passes_console_lines_and_marks_the_operation(self):
        seen = []
        report = config_autofix.Report(diagnoses=("checked",))

        def fake_auto_fix(server, console_lines):
            seen.append((server, list(console_lines), sm.server_operation(server)))
            return report

        with mock.patch.object(config_autofix, "auto_fix", fake_auto_fix):
            result = asyncio.run(sm.auto_fix_server(self.server, ["a line"]))

        self.assertIs(result, report)
        self.assertEqual(seen, [(self.server, ["a line"], "auto fix")])
        self.assertIsNone(sm.server_operation(self.server))

    def test_reinstall_uses_the_current_version_and_keeps_user_files(self):
        catalog = mock.Mock()
        catalog.download_url.return_value = "https://cdn.test/1.21.4.jar"
        installed = []
        report = config_autofix.Report(needs_reinstall=True)
        settings = (self.server.config.name, self.server.config.version,
                    self.server.config.ram_gb)

        with mock.patch.object(sm.manager, "catalog", catalog), \
                mock.patch.object(self.server, "install",
                                  lambda url: installed.append(url)), \
                mock.patch.object(config_autofix, "auto_fix", return_value=report):
            result = asyncio.run(sm.auto_fix_server(self.server))

        catalog.download_url.assert_called_once_with(ServerType.PAPER, "1.21.4")
        self.assertEqual(installed, ["https://cdn.test/1.21.4.jar"])
        self.assertEqual(len(result.applied), 1)
        self.assertEqual(result.applied[0].filename, "server.jar")
        self.assertEqual((self.server.config.name, self.server.config.version,
                          self.server.config.ram_gb), settings)
        self.assertEqual((self.server.server_dir / "server.properties").read_text(
            encoding="utf-8"), "motd=keep\n")

    def test_running_server_cannot_be_auto_fixed(self):
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        with self.assertRaises(ServerRunningError):
            asyncio.run(sm.auto_fix_server(self.server))


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=2, id="restart",
                              path=Path(self.tmp.name))
        self.server = PaperServer(config)

    def tearDown(self):
        sm._operations.clear()  # pylint: disable=protected-access
        self.tmp.cleanup()

    def test_can_restart_follows_state_and_busy(self):
        self.assertTrue(sm.can_restart(self.server))  # stopped and idle
        for state in (ServerState.STARTING, ServerState.RUNNING):
            self.server._state = state  # pylint: disable=protected-access
            self.assertTrue(sm.can_restart(self.server))
        self.server._state = ServerState.STOPPING  # pylint: disable=protected-access
        self.assertFalse(sm.can_restart(self.server))
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        sm._operations[self.server.id] = "backup"  # pylint: disable=protected-access
        self.assertFalse(sm.can_restart(self.server))

    def test_restart_stops_then_starts_the_server_and_tunnel(self):
        calls = []

        async def fake_stop(_timeout):
            calls.append("stop")
            self.server._state = ServerState.STOPPED  # pylint: disable=protected-access

        async def fake_start():
            calls.append("start")
            self.server._state = ServerState.STARTING  # pylint: disable=protected-access

        craftip = mock.Mock()
        craftip.server_config.return_value = mock.Mock(enabled=True)
        craftip.stop_tunnel = mock.AsyncMock(side_effect=lambda _s: calls.append("tunnel-stop"))
        craftip.start_tunnel = mock.AsyncMock(side_effect=lambda _s: calls.append("tunnel-start"))
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access

        with mock.patch.object(sm, "_craftip", return_value=craftip), \
                mock.patch.object(sm, "_settings", lambda: {}), \
                mock.patch.object(sm, "player_tracking_enabled", lambda _s: False), \
                mock.patch.object(self.server, "stop", fake_stop), \
                mock.patch.object(self.server, "start", fake_start):
            asyncio.run(sm.restart_server(self.server))

        self.assertEqual(calls, ["tunnel-stop", "stop", "start", "tunnel-start"])

    def test_restart_does_not_start_when_the_stop_failed(self):
        started = []

        async def fake_stop(_timeout):
            pass  # still RUNNING: the graceful stop didn't work

        async def fake_start():
            started.append(True)

        craftip = mock.Mock()
        craftip.stop_tunnel = mock.AsyncMock()
        self.server._state = ServerState.RUNNING  # pylint: disable=protected-access
        with mock.patch.object(sm, "_craftip", return_value=craftip), \
                mock.patch.object(self.server, "stop", fake_stop), \
                mock.patch.object(self.server, "start", fake_start):
            asyncio.run(sm.restart_server(self.server))

        self.assertEqual(started, [])


class DeferredUninstallTests(unittest.TestCase):
    """Queued addon removals are applied on real state transitions, not on a timer."""

    def setUp(self):
        from mcsc_gui.core import modrinth  # pylint: disable=import-outside-toplevel

        self.modrinth = modrinth
        self.tmp = tempfile.TemporaryDirectory()
        config = ServerConfig("Test", "1.21.4", ServerType.PAPER, ram_gb=2, id="uninstall",
                              path=Path(self.tmp.name))
        self.server = PaperServer(config)
        sm._attach(self.server)  # pylint: disable=protected-access

    def tearDown(self):
        sm._detach(self.server)  # pylint: disable=protected-access
        self.tmp.cleanup()

    def _transitions(self):
        self.server._set_state(ServerState.STARTING)  # pylint: disable=protected-access
        self.server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
        self.server._set_state(ServerState.STOPPING)  # pylint: disable=protected-access
        self.server._set_state(ServerState.STOPPED)  # pylint: disable=protected-access
        self.server._set_state(ServerState.STOPPED)  # pylint: disable=protected-access
        self.server._set_state(ServerState.STARTING)  # pylint: disable=protected-access
        self.server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access

    def test_flush_on_stop_and_start_transitions_only(self):
        calls = []

        async def scenario():
            with mock.patch.object(self.modrinth, "flush_uninstalls", create=True,
                                   side_effect=lambda s: calls.append("uninstall")), \
                    mock.patch.object(self.modrinth, "flush_installs", create=True,
                                      side_effect=lambda s: calls.append("install")), \
                    mock.patch.object(sm, "send_event_async", mock.AsyncMock()):
                self._transitions()

        asyncio.run(scenario())

        # One flush for the first start, one for the stop, one for the restart:
        # RUNNING, STOPPING and repeated states are not transitions we care about.
        self.assertEqual(calls, ["uninstall", "install"] * 3)
        # The sync listener must run before the async telemetry/backup one.
        self.assertIs(self.server._state_listeners[0],  # pylint: disable=protected-access
                      sm._on_state_change_deferred)  # pylint: disable=protected-access
        self.assertIs(self.server._state_listeners[1],  # pylint: disable=protected-access
                      sm._on_state_change)  # pylint: disable=protected-access

    def test_failing_flush_does_not_break_state_changes(self):
        async def scenario():
            with mock.patch.object(self.modrinth, "flush_uninstalls", create=True,
                                   side_effect=RuntimeError("boom")), \
                    mock.patch.object(sm, "send_event_async", mock.AsyncMock()):
                self._transitions()

        asyncio.run(scenario())
        self.assertIs(self.server.state, ServerState.RUNNING)


if __name__ == "__main__":
    unittest.main()
