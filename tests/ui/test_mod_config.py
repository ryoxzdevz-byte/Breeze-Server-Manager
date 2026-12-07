"""Mod config discovery and the Mod config page."""

import json
import zipfile

from mcsc_gui.core import mod_configs
from mcsc_gui.ui.pages import server_mod_config
from mcsc_gui.ui.pages.server_mod_config import ModConfigRow, ServerModConfigPage
from mcsc_gui.ui.server_events import ServerEvents


def _make_mod(path, mod_id: str, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as jar:
        jar.writestr("META-INF/mods.toml",
                     f'modLoader="javafml"\n[[mods]]\nmodId="{mod_id}"\n'
                     f'displayName="{name}"\n')


def _direct_run_blocking(monkeypatch):
    def fake(fn, *args, **kwargs):
        callback = kwargs.get("on_success")
        work_kwargs = {
            key: value for key, value in kwargs.items()
            if key not in {"progress", "success", "disable", "on_success", "on_error",
                           "show_errors"}
        }
        result = fn(*args, **work_kwargs)
        if callback is not None:
            callback(result)
        return None

    monkeypatch.setattr(server_mod_config, "run_blocking", fake)


def test_discover_groups_config_files_by_mod_id(make_server):
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    (config / "examplemod.toml").write_text("enabled = true\n", encoding="utf-8")
    (config / "othermod.yml").write_text("enabled: true\n", encoding="utf-8")

    entries = mod_configs.discover(server)

    by_name = {entry.name: entry for entry in entries}
    assert by_name["examplemod"].files == ("config/examplemod.toml",)
    assert by_name["Other config files"].files == ("config/othermod.yml",)


def test_discover_reads_fabric_mod_ids(make_server):
    server = make_server()
    jar = server.server_dir / "mods" / "fabric-thing-1.0.jar"
    jar.parent.mkdir(parents=True)
    with zipfile.ZipFile(jar, "w") as archive:
        archive.writestr("fabric.mod.json",
                         json.dumps({"id": "fabricthing", "name": "Fabric Thing"}))
    config = server.server_dir / "config" / "fabricthing"
    config.mkdir(parents=True)
    (config / "main.json").write_text("{}", encoding="utf-8")

    [entry] = mod_configs.discover(server)

    assert entry.files == ("config/fabricthing/main.json",)
    assert entry.file_name == jar.name


def test_editable_config_rejects_files_outside_config_folders(make_server):
    server = make_server()
    (server.server_dir / "config").mkdir()
    (server.server_dir / "config" / "allowed.toml").write_text("a = 1\n", encoding="utf-8")
    (server.server_dir / "server.properties").write_text("motd=Hi\n", encoding="utf-8")

    assert mod_configs.is_editable_config(server, "config/allowed.toml")
    assert not mod_configs.is_editable_config(server, "server.properties")
    assert not mod_configs.is_editable_config(server, "../outside.toml")


def test_mod_config_page_lists_display_names_and_emits_the_file(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    first = config / "examplemod.toml"
    second = config / "examplemod-extra.toml"
    first.write_text("a = 1\n", encoding="utf-8")
    second.write_text("b = 2\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerModConfigPage(server, events)
    qtbot.addWidget(page)
    requested = []
    page.mod_config_requested.connect(lambda sid, filename: requested.append((sid, filename)))
    try:
        assert page.section == "mod_config"
        # One row per file, like the Configuration page: no combo to open.
        assert len(page.rows) == 2
        by_file = {row.filename: row for row in page.rows}
        assert sorted(by_file) == [
            "config/examplemod-extra.toml", "config/examplemod.toml"]
        row = by_file["config/examplemod-extra.toml"]
        assert isinstance(row, ModConfigRow)
        assert row.entry.name == "examplemod"
        assert row.current_file() == "config/examplemod-extra.toml"

        row.edit_button.click()
        assert requested == [(server.id, "config/examplemod-extra.toml")]
    finally:
        page.dispose()
        events.close()


def test_mod_config_rows_line_up_like_configuration(qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    (config / "examplemod.toml").write_text("a = 1\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerModConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page._rows_layout.contentsMargins().left() == 0
        assert page._rows_layout.contentsMargins().top() == 0
        assert page.rows[0].edit_button.isEnabled()
    finally:
        page.dispose()
        events.close()


def test_mod_config_page_uses_the_warm_cache_without_a_loading_state(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    (config / "examplemod.toml").write_text("a = 1\n", encoding="utf-8")

    # Warm the cache as the first visit would.
    assert mod_configs.cached(server) is None
    mod_configs.discover(server)
    assert mod_configs.cached(server) is not None

    # A later visit builds its rows in __init__, before any async callback.
    monkeypatch.setattr(server_mod_config, "run_blocking",
                        lambda *a, **kw: None)
    events = ServerEvents(track_registry=False)
    page = ServerModConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        assert len(page.rows) == 1
        assert page.status.text() == "Config file"
    finally:
        page.dispose()
        events.close()


def test_mod_config_page_can_search_by_file_name(qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    (config / "examplemod.toml").write_text("a = 1\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerModConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        page.search.setText("nothing-matches")
        assert page.rows == []
        page.search.setText("examplemod")
        assert len(page.rows) == 1
    finally:
        page.dispose()
        events.close()


def test_discover_reuses_cached_jar_metadata(make_server, monkeypatch):
    """Reopening Mod config must not read every jar again."""
    server = make_server()
    _make_mod(server.server_dir / "mods" / "examplemod-2.0.jar", "examplemod", "Example Mod")
    config = server.server_dir / "config"
    config.mkdir(parents=True)
    (config / "examplemod.toml").write_text("enabled = true\n", encoding="utf-8")

    reads = []
    original = mod_configs._read_jar_mod_ids

    def counting(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(mod_configs, "_read_jar_mod_ids", counting)
    first = mod_configs.discover(server)
    second = mod_configs.discover(server)

    assert first == second
    assert len(reads) == 1
