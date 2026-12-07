import yaml
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QComboBox

from mcsc_gui.ui import config_help, config_model as cm
from mcsc_gui.ui.pages.config_editor import ConfigEditorPage
from mcsc_gui.ui.widgets.common import ToggleSwitch

PROPERTIES = (
    "#Minecraft server properties\n"
    "motd=A Minecraft Server\n"
    "max-players=20\n"
    "pvp=true\n"
    "level-seed=\n"
    "rate=007\n"
)


def value_item(model, key):
    root = model.invisibleRootItem()
    for row in range(root.rowCount()):
        if root.child(row, 0).text() == key:
            return root.child(row, 1)
    raise KeyError(key)


def proxy_value_index(page, *path):
    """Proxy value cell for a (possibly nested) key path."""
    parent = QModelIndex()
    key_index = QModelIndex()
    for part in path:
        key_index = QModelIndex()
        for row in range(page.proxy.rowCount(parent)):
            candidate = page.proxy.index(row, 0, parent)
            if candidate.data() == part:
                key_index = candidate
                break
        assert key_index.isValid(), f"missing key {part!r} in {path}"
        parent = key_index
    return page.proxy.index(key_index.row(), 1, key_index.parent())


def test_properties_round_trip(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(PROPERTIES, encoding="utf-8")

    page = ConfigEditorPage(server, "server.properties")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)
    assert not page.dirty
    assert not page.save_button.isEnabled()

    value_item(page.model, "motd").setText("Hello from Qt")
    value_item(page.model, "max-players").setText("42")
    value_item(page.model, "pvp").setCheckState(Qt.CheckState.Unchecked)
    assert page.dirty
    assert not page.can_leave()
    assert page.save_button.isEnabled()

    with qtbot.waitSignal(page.saved, timeout=2000):
        page.save()
    assert not page.dirty

    text = (server.server_dir / "server.properties").read_text(encoding="utf-8")
    assert text.startswith("#Minecraft server properties\n")  # header kept
    assert server.read_config("server.properties") == {
        "motd": "Hello from Qt",
        "max-players": "42",
        "pvp": "false",
        "level-seed": "",
        "rate": "007",  # not an exact int: kept as text
    }


def test_nested_yaml_round_trip(make_server):
    server = make_server()
    data = {
        "settings": {"debug": False, "timeout": 30, "ratio": 0.5, "name": None},
        "worlds": ["world", "nether"],
        "top": "value",
    }
    (server.server_dir / "spigot.yml").write_text(yaml.safe_dump(data, sort_keys=False),
                                                  encoding="utf-8")
    loaded = server.read_config("spigot.yml")
    model = cm.build_model(loaded)
    assert not cm.is_flat(loaded)
    assert cm.model_to_data(model) == data

    settings = model.invisibleRootItem().child(0, 0)
    settings.child(1, 1).setText("45")  # timeout
    settings.child(0, 1).setCheckState(Qt.CheckState.Checked)  # debug
    settings.child(2, 1).setText("not a float")  # invalid: original kept
    server.write_config("spigot.yml", cm.model_to_data(model))

    reread = server.read_config("spigot.yml")
    assert reread["settings"] == {"debug": True, "timeout": 45, "ratio": 0.5, "name": None}
    assert reread["worlds"] == ["world", "nether"]


def test_unreadable_file_leaves_an_empty_usable_editor(qtbot, bridge, make_server):
    server = make_server()
    page = ConfigEditorPage(server, "server.properties")  # never generated
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)
    assert page.model.rowCount() == 0
    assert page.add_button.isEnabled()
    assert not page.dirty

    cm.add_entry(page.model, "motd", "")
    assert cm.model_to_data(page.model) == {"motd": ""}


def test_filter_matches_nested_keys(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "bukkit.yml").write_text(
        "settings:\n  allow-end: true\n  warn-on-overload: true\nspawn-limits:\n  monsters: 70\n",
        encoding="utf-8")
    page = ConfigEditorPage(server, "bukkit.yml")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)
    assert page._filter_timer.interval() == 140  # pylint: disable=protected-access
    page.search.setText("monsters")
    qtbot.waitUntil(lambda: page.proxy.rowCount() == 1, timeout=2000)
    assert page.proxy.rowCount() == 1  # only "spawn-limits" (parent of the match)


def test_editor_explains_settings_and_uses_switches_for_booleans(
        qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(PROPERTIES, encoding="utf-8")
    page = ConfigEditorPage(server, "server.properties")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)

    pvp = value_item(page.model, "pvp")
    assert pvp.data(cm.TYPE_ROLE) == cm.BOOL
    assert "players damage each other" in pvp.toolTip().lower()

    motd = value_item(page.model, "motd")
    assert "multiplayer list" in motd.toolTip().lower()
    page.view.setCurrentIndex(page.proxy.index(0, 1))
    assert "multiplayer list" in page.help_label.text().lower()


def test_editor_has_one_real_switch_and_a_dropdown_with_inline_help(
        qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        PROPERTIES + "difficulty=hard\n", encoding="utf-8")
    page = ConfigEditorPage(server, "server.properties")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)

    def proxy_row(key):
        for row in range(page.proxy.rowCount()):
            index = page.proxy.index(row, 0)
            if index.data() == key:
                return row
        raise KeyError(key)

    pvp_index = page.proxy.index(proxy_row("pvp"), 1)
    switch = page.view.indexWidget(pvp_index)
    assert isinstance(switch, ToggleSwitch)
    assert switch.isChecked()
    assert switch.text() == ""  # no duplicate "true"/"false" text
    switch.setChecked(False)
    assert value_item(page.model, "pvp").checkState() == Qt.CheckState.Unchecked
    assert page.dirty

    difficulty_index = page.proxy.index(proxy_row("difficulty"), 1)
    combo = page.view.indexWidget(difficulty_index)
    assert isinstance(combo, QComboBox)
    assert combo.currentData() == "hard"
    combo.setCurrentIndex(combo.findData("peaceful"))
    assert value_item(page.model, "difficulty").text() == "peaceful"

    description = page.proxy.index(proxy_row("difficulty"), 2).data()
    assert config_help.description("server.properties", "difficulty") in description
    assert page.proxy.headerData(2, Qt.Orientation.Horizontal) == "Description"


def test_switches_and_combos_are_rebuilt_after_search_filter(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        PROPERTIES + "difficulty=hard\n", encoding="utf-8")
    page = ConfigEditorPage(server, "server.properties")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)

    page.search.setText("difficulty")
    qtbot.waitUntil(lambda: page.proxy.rowCount() == 1, timeout=2000)
    page.search.clear()
    qtbot.waitUntil(lambda: page.proxy.rowCount() == page.model.rowCount(), timeout=2000)
    pvp_index = proxy_value_index(page, "pvp")
    difficulty_index = proxy_value_index(page, "difficulty")
    pvp_switch = page.view.indexWidget(pvp_index)
    combo = page.view.indexWidget(difficulty_index)
    assert isinstance(pvp_switch, ToggleSwitch)
    assert isinstance(combo, QComboBox)
    assert pvp_switch.isChecked()
    assert combo.currentData() == "hard"

    # Re-installing is idempotent: the live widgets are reused, not duplicated.
    page._refresh_value_widgets()  # pylint: disable=protected-access
    assert page.view.indexWidget(pvp_index) is pvp_switch
    pvp_switch.click()
    assert value_item(page.model, "pvp").checkState() == Qt.CheckState.Unchecked
    combo.setCurrentIndex(combo.findData("peaceful"))
    assert value_item(page.model, "difficulty").text() == "peaceful"


def test_nested_switch_saves_and_survives_nested_filter(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "bukkit.yml").write_text(
        "settings:\n  allow-end: true\n  warn-on-overload: true\n"
        "spawn-limits:\n  monsters: 70\n", encoding="utf-8")
    page = ConfigEditorPage(server, "bukkit.yml")
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.view is not None, timeout=2000)

    allow_end_index = proxy_value_index(page, "settings", "allow-end")
    switch = page.view.indexWidget(allow_end_index)
    assert isinstance(switch, ToggleSwitch)
    assert switch.isChecked()

    page.search.setText("allow-end")
    qtbot.waitUntil(lambda: page.proxy.rowCount() == 1, timeout=2000)
    page.search.clear()
    qtbot.waitUntil(lambda: page.proxy.rowCount() == page.model.rowCount(), timeout=2000)
    allow_end_index = proxy_value_index(page, "settings", "allow-end")
    switch = page.view.indexWidget(allow_end_index)
    assert isinstance(switch, ToggleSwitch)
    switch.click()
    assert page.dirty
    assert page.data()["settings"]["allow-end"] is False

    with qtbot.waitSignal(page.saved, timeout=2000):
        page.save()
    assert server.read_config("bukkit.yml")["settings"]["allow-end"] is False
