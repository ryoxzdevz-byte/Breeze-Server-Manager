"""Guided config: one grouped page, all editable keys, real RCON/redstone saves."""

import yaml
from PySide6.QtWidgets import QComboBox, QLabel

from mcsc_gui.ui import config_sections as cs
from mcsc_gui.ui.pages.guided_config import SectionHeader, ServerGuidedConfigPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.server_setting_specs import GROUPS as SETTINGS_GROUPS
from mcsc_gui.ui.widgets.common import ToggleSwitch


def test_classification_and_flatten_are_path_aware():
    assert cs.classify("server.properties", ("enable-rcon",)) == "RCON"
    assert cs.classify("config/paper-world-defaults.yml",
                       ("misc", "redstone-implementation")) == "REDSTONE"
    assert cs.classify("config/purpur-global.yml", ("anticheat", "enabled")) == "ANTICHEAT"
    assert list(cs.flatten({"a": {"b": 1}, "c": True})) == [(("a", "b"), 1), (("c",), True)]
    assert list(cs.flatten({"list": [], "map": {"x": 1}, "none": None})) == [
        (("map", "x"), 1)]  # complex values are never shown as text


def test_guided_editor_saves_every_file_and_emits_config_changed(
        qtbot, bridge, make_server):
    server = make_server()
    properties = server.server_dir / "server.properties"
    properties.write_text(
        "motd=A Minecraft Server\\n\nwhitelist=false\nenable-rcon=false\n"
        "rcon.password=old-password\nview-distance=12\nlevel-type=FLAT\n",
        encoding="utf-8")
    world_file = server.config_file_path("config/paper-world-defaults.yml")
    world_file.parent.mkdir(parents=True, exist_ok=True)
    world_file.write_text("misc:\n  redstone-implementation: ALT\n", encoding="utf-8")

    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    changes = []
    events.config_changed.connect(changes.append)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        assert set(page.section_cards) >= {"RCON", "REDSTONE", "RENDER", "GENERAL"}
        assert any("Plugin and mod configs" in item.text()
                   for item in page.findChildren(QLabel))
        # Groups start closed; controls only exist once their group is opened.
        assert page.expanded == set()
        assert page.controls == {}

        page._toggle_section("RCON")
        page._toggle_section("REDSTONE")
        rcon = page.controls[("server.properties", ("enable-rcon",))]
        assert not rcon.isChecked()
        rcon.setChecked(True)
        redstone = page.controls[
            ("config/paper-world-defaults.yml", ("misc", "redstone-implementation"))]
        assert isinstance(redstone, QComboBox)
        redstone.setCurrentText("VANILLA")
        assert page.can_leave() is False
        page.motd.title_edit.setText("&aBreeze &creloaded")
        page.motd.description_edit.setText("Join now")
        page.save()
        qtbot.waitUntil(lambda: "Settings saved" in page.status.text(), timeout=5000)

        text = properties.read_text(encoding="utf-8")
        assert "enable-rcon=true" in text
        assert "whitelist=false" in text  # untouched keys survive
        assert "motd=\\u00A7aBreeze \\u00A7creloaded\\nJoin now" in text
        assert "redstone-implementation: VANILLA" in world_file.read_text(encoding="utf-8")
        assert changes == [server.id]
        assert page.can_leave() is True
    finally:
        page.dispose()
        events.close()


def test_guided_save_never_turns_yaml_lists_into_strings(qtbot, bridge, make_server):
    """Stringifying registry-key lists is what crashes Paper/Purpur on start."""
    server = make_server()
    path = server.config_file_path("config/paper-global.yml")
    path.parent.mkdir(parents=True, exist_ok=True)
    original = {
        "anticheat": {"obfuscation": {"items": {"all-models": {
            "dont-obfuscate": ["minecraft:lodestone_tracker"],
        }}}},
        "unsupported-settings": {"oversized-item-component-sanitizer": {
            "dont-sanitize": [],
        }},
        "misc": {"chat-threads": {"chat-executor-core-size": -1}},
    }
    path.write_text(yaml.safe_dump(original, sort_keys=False), encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        offered = {option.dotted for option in page.options}
        assert "anticheat.obfuscation.items.all-models.dont-obfuscate" not in offered
        assert "unsupported-settings.oversized-item-component-sanitizer.dont-sanitize" \
            not in offered

        option = next(o for o in page.options
                      if o.filename == "config/paper-global.yml"
                      and o.key == "chat-executor-core-size")
        page._toggle_section(option.section)
        page.controls[(option.filename, option.path)].setText("2")
        page.save()
        qtbot.waitUntil(lambda: "Settings saved" in page.status.text(), timeout=5000)

        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert saved["anticheat"]["obfuscation"]["items"]["all-models"][
            "dont-obfuscate"] == ["minecraft:lodestone_tracker"]
        assert saved["unsupported-settings"]["oversized-item-component-sanitizer"][
            "dont-sanitize"] == []
        assert saved["misc"]["chat-threads"]["chat-executor-core-size"] == 2
    finally:
        page.dispose()
        events.close()


def test_guided_options_are_not_duplicated_from_other_sections(make_server):
    """Server Settings, MOTD and Breeze-managed keys appear only in their own UI."""
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "\n".join(f"{key}=value" for key in sorted(cs.MANAGED_KEYS)) +
        "\nlevel-type=FLAT\nenable-rcon=false\n",
        encoding="utf-8")
    expected = {spec.key for group in SETTINGS_GROUPS for spec in group.specs}

    options, raw = cs.collect(server)
    offered = {option.dotted for option in options}
    assert expected <= cs.MANAGED_KEYS
    assert not offered & cs.MANAGED_KEYS
    assert "level-type" in offered and "enable-rcon" in offered
    # The raw data is untouched: saving another option must not drop these keys.
    for key in expected | {"enable-query", "query.port"}:
        assert key in raw["server.properties"]


def test_whitelist_aliases_are_shown_once(make_server):
    """Legacy `white-list` and modern `whitelist` are one guided setting."""
    server = make_server()
    properties = server.server_dir / "server.properties"

    properties.write_text("white-list=true\nenable-rcon=false\n", encoding="utf-8")
    options, raw = cs.collect(server)
    aliases = [option for option in options
               if option.key in {"whitelist", "white-list"}]
    assert len(aliases) == 1
    assert aliases[0].key == "whitelist"
    assert aliases[0].value is True  # legacy value is not lost
    assert raw["server.properties"]["white-list"] == "true"

    # When both keys exist, the modern key wins, as it does at runtime.
    properties.write_text("white-list=true\nwhitelist=false\n", encoding="utf-8")
    options, raw = cs.collect(server)
    aliases = [option for option in options
               if option.key in {"whitelist", "white-list"}]
    assert len(aliases) == 1
    assert aliases[0].key == "whitelist"
    assert aliases[0].value is False
    assert raw["server.properties"] == {"white-list": "true", "whitelist": "false"}


def test_guided_search_uses_cached_text_and_builds_only_matching_rows(
        qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "enable-rcon=false\nrcon.password=secret\nview-distance=10\n"
        "level-type=FLAT\nwhite-list=true\n",
        encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        assert page._filter_timer.interval() == 140
        assert len(page._option_search) == len(page.options)
        assert not page.section_rows

        searches = []
        page._search_text = lambda option: searches.append(option) or ""

        page.search.setText("rcon")
        qtbot.waitUntil(lambda: "RCON" in page.expanded, timeout=5000)
        assert set(page.section_rows) == {"RCON"}

        page.search.setText("white")
        qtbot.waitUntil(
            lambda: any(option.key == "whitelist"
                        for option, _row in page.section_rows.get("ANTICHEAT", ())),
            timeout=5000)
        whitelist_row = next(row for option, row in page.section_rows["ANTICHEAT"]
                             if option.key == "whitelist")
        assert not whitelist_row.isHidden()
        assert searches == []  # no repeated join/casefold per keystroke
    finally:
        page.dispose()
        events.close()


def test_guided_search_hides_whole_cards_without_matches(qtbot, bridge, make_server):
    """Empty groups must not stay in the layout as empty rectangles."""
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "enable-rcon=false\nrcon.password=secret\nwhite-list=true\n",
        encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        assert all(not card.isHidden() for card in page.section_cards.values())

        page.search.setText("whitelist")
        qtbot.waitUntil(
            lambda: any(card.isHidden() for card in page.section_cards.values()),
            timeout=5000)
        option = next(o for o in page.options if o.key == "whitelist")
        hidden = {sid for sid, card in page.section_cards.items() if card.isHidden()}
        assert hidden
        assert option.section not in hidden
        assert not page.section_cards[option.section].isHidden()
        assert all(page.section_headers[sid].isHidden() for sid in hidden)
        assert all(page.section_bodies[sid].isHidden() for sid in hidden)
        assert not any(row.isVisible()
                       for sid in hidden for _option, row in page.section_rows.get(sid, ()))

        page.search.clear()
        qtbot.waitUntil(lambda: all(not card.isHidden()
                                    for card in page.section_cards.values()), timeout=5000)
    finally:
        page.dispose()
        events.close()


def test_guided_groups_start_closed_and_build_rows_once(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "level-type=FLAT\nview-distance=10\nenable-rcon=false\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        assert all(body.isHidden() for body in page.section_bodies.values())
        assert all(isinstance(header, SectionHeader)
                   for header in page.section_headers.values())
        assert not page.section_rows and not page.controls
        assert "Click a group to open its options." in [
            item.text() for item in page.findChildren(QLabel)]

        page._toggle_section("GENERAL")
        body = page.section_bodies["GENERAL"]
        assert not body.isHidden()
        assert page.expanded == {"GENERAL"}
        rows = page.section_rows["GENERAL"]
        assert rows and all(not row.isHidden() for _option, row in rows)
        assert len(page.controls) == len(page.section_options["GENERAL"])

        page._toggle_section("GENERAL")
        assert body.isHidden() and page.expanded == set()
        assert len(page.controls) == len(rows)  # collapsed, not discarded
        page._toggle_section("GENERAL")
        assert len(page.section_rows["GENERAL"]) == len(rows)  # built only once
    finally:
        page.dispose()
        events.close()


def test_guided_search_opens_matches_and_filters_without_rebuilding(
        qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "enable-rcon=false\nrcon.password=secret\nview-distance=10\n"
        "level-type=FLAT\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        page.search.setText("rcon")
        qtbot.waitUntil(lambda: "RCON" in page.expanded, timeout=5000)
        assert not page.section_bodies["RCON"].isHidden()
        assert page.section_headers["GENERAL"].isHidden()
        rcon_rows = [row for _option, row in page.section_rows["RCON"]]
        assert rcon_rows and all(not row.isHidden() for row in rcon_rows)

        page.search.clear()
        qtbot.waitUntil(lambda: not page.section_headers["GENERAL"].isHidden(), timeout=5000)
        assert all(not row.isHidden()
                   for _option, row in page.section_rows["RCON"])
        built = {key: len(rows) for key, rows in page.section_rows.items()}
        page.search.setText("rcon")
        qtbot.waitUntil(lambda: page.section_headers["GENERAL"].isHidden(), timeout=5000)
        assert {key: len(rows) for key, rows in page.section_rows.items()} == built
    finally:
        page.dispose()
        events.close()


def test_guided_switch_toggles_and_marks_page_dirty(qtbot, bridge, make_server):
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "enable-rcon=false\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: bool(page._loaded and page._initial_motd), timeout=5000)
        page._toggle_section("RCON")
        control = page.controls[("server.properties", ("enable-rcon",))]
        assert isinstance(control, ToggleSwitch)
        assert not control.isChecked()
        assert page.can_leave() is True

        control.click()
        assert control.isChecked()
        assert page.can_leave() is False
        changes = page._changes()
        assert changes["server.properties"]["enable-rcon"] == "true"

        control.click()
        assert not control.isChecked()
        assert page._changes() == {}
    finally:
        page.dispose()
        events.close()


def test_motd_and_server_settings_share_one_full_page_scroll(
        qtbot, bridge, make_server):
    """Scrolling must move the MOTD off-screen to reveal the settings below."""
    server = make_server()
    (server.server_dir / "server.properties").write_text(
        "enable-rcon=false\n", encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerGuidedConfigPage(server, events)
    qtbot.addWidget(page)
    try:
        qtbot.waitUntil(lambda: page._loaded, timeout=5000)
        content = page.scroll.widget()
        assert content.isAncestorOf(page.motd)
        assert content.isAncestorOf(page.section_cards["RCON"])
        # The MOTD is above the settings inside the same scroll area, so the
        # page body only hosts that one scroll flow.
        assert content.layout().indexOf(page.motd.parentWidget()) < \
            content.layout().indexOf(page.section_cards["RCON"].parentWidget())
    finally:
        page.dispose()
        events.close()
