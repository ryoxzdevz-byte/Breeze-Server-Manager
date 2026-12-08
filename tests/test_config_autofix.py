"""Manual Auto fix: log analysis and narrowly backed-up config repairs."""

import json
import zipfile
from pathlib import Path

import pytest
import yaml

from breeze_core import (
    PaperServer, PurpurServer, ServerConfig, ServerRunningError, ServerState,
    ServerType,
)

from breeze.core import config_autofix as autofix
from breeze.core import server_manager as sm
from breeze.core import user_settings


def make_server(tmp_path: Path) -> PaperServer:
    folder = tmp_path / "srv"
    folder.mkdir(parents=True, exist_ok=True)
    return PaperServer(ServerConfig(
        "Test", "1.21.4", ServerType.PAPER, ram_gb=2, id="srv", path=folder))


def global_config(server: PaperServer) -> Path:
    path = server.config_file_path("config/paper-global.yml")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def world_config(server: PaperServer) -> Path:
    path = server.config_file_path("config/paper-world-defaults.yml")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def build_settings(tmp_path: Path, *, enabled: bool, monkeypatch) -> None:
    settings = tmp_path / "user_settings.json"
    settings.write_text(json.dumps({"auto_config_fix": enabled}), encoding="utf-8")
    monkeypatch.setattr(user_settings, "USER_SETTINGS_PATH", str(settings))


def write_latest_log(server: PaperServer, text: str) -> Path:
    logs = Path(server.server_dir) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / "latest.log"
    path.write_text(text, encoding="utf-8")
    return path


CRASH_LOG = """\
[22:59:51 ERROR]: [EnumValueSerializer] Invalid enum constant provided, expected one of [PEACEFUL, EASY, NORMAL, HARD], but got ['HARD']
[22:59:51 ERROR]: [EnumValueSerializer] Invalid enum constant provided, expected one of [PEACEFUL, EASY, NORMAL, HARD], but got ['NORMAL', 'HARD']
org.spongepowered.configurate.serialize.SerializationException: [entities, spawning, filtered-entity-tag-nbt-paths] of type NbtPath: com.mojang.brigadier.exceptions.CommandSyntaxException: Expected integer at position 1: [<--[HERE]
"""

NULL_LIST_LOG = """\
[15:23:29 ERROR]: Encountered an unexpected exception
java.lang.NullPointerException: Cannot invoke "java.util.List.forEach(java.util.function.Consumer)" because the return value of "org.purpurmc.purpur.PurpurWorldConfig.getList(String, Object)" is null
\tat org.purpurmc.purpur.PurpurWorldConfig.silkTouchSettings(PurpurWorldConfig.java:532)
"""


def test_setting_still_controls_the_full_scan():
    assert "auto_config_fix" in user_settings.KNOWN_SETTINGS
    assert user_settings.TYPES_CONVERTION["auto_config_fix"]("false") is False
    assert user_settings.TYPES_CONVERTION["auto_config_fix"]("true") is True


def test_repairs_stringified_registry_lists_and_keeps_comments(tmp_path):
    server = make_server(tmp_path)
    path = global_config(server)
    original = (
        "# Purpur global config\n"
        "unsupported-settings:\n"
        "  oversized-item-component-sanitizer:\n"
        "    dont-sanitize: '[]' # keep me\n"
        "anticheat:\n"
        "  obfuscation:\n"
        "    items:\n"
        "      model-overrides:\n"
        "        'minecraft:elytra':\n"
        "          dont-obfuscate: '[''minecraft:damage'']'\n"
        "      all-models:\n"
        "        dont-obfuscate: '[''minecraft:lodestone_tracker'']'\n"
        "misc:\n"
        "  redstone-implementation: VANILLA\n"
    )
    path.write_text(original, encoding="utf-8")

    report = autofix.repair(server)
    assert len(report.applied) == 3
    assert not report.skipped
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["unsupported-settings"]["oversized-item-component-sanitizer"][
        "dont-sanitize"] == []
    assert data["anticheat"]["obfuscation"]["items"]["model-overrides"][
        "minecraft:elytra"]["dont-obfuscate"] == ["minecraft:damage"]
    assert data["anticheat"]["obfuscation"]["items"]["all-models"][
        "dont-obfuscate"] == ["minecraft:lodestone_tracker"]
    assert data["misc"]["redstone-implementation"] == "VANILLA"

    updated = path.read_text(encoding="utf-8")
    assert updated.startswith("# Purpur global config\n")
    assert "# keep me" in updated

    backups = list(path.parent.glob(f"{path.name}.{autofix.BACKUP_TAG}-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original

    # A second pass is a no-op: no rewrite, no extra backup, no user report.
    assert not autofix.repair(server).changed
    assert len(list(path.parent.glob(f"{path.name}.{autofix.BACKUP_TAG}-*.bak"))) == 1


def test_unknown_values_are_never_rewritten(tmp_path):
    server = make_server(tmp_path)
    path = global_config(server)
    original = "a: '[''not a registry key'']'\nb: [1, 2]\nc: plain text\nd: 4\n"
    path.write_text(original, encoding="utf-8")

    assert not autofix.repair(server).fixes
    assert path.read_text(encoding="utf-8") == original
    assert not list(path.parent.glob(f"{path.name}.{autofix.BACKUP_TAG}-*.bak"))


def test_duplicate_keys_and_invalid_port_are_repaired(tmp_path):
    server = make_server(tmp_path)
    path = server.config_file_path("server.properties")
    path.write_text(
        "# header\nserver-port=abc\nmotd=Hello\nserver-port=25566\n", encoding="utf-8")

    report = autofix.repair(server)
    assert len(report.applied) == 2
    assert path.read_text(encoding="utf-8") == (
        "# header\nserver-port=25565\nmotd=Hello\n")
    assert any(fix.filename == "server.properties" for fix in report.applied)
    assert not autofix.repair(server).changed


def test_empty_yaml_is_normalized_and_stale_jar_is_recovered(tmp_path):
    server = make_server(tmp_path)
    config = global_config(server)
    config.write_text("", encoding="utf-8")
    incomplete = server.server_dir / "server.jar.part"
    with zipfile.ZipFile(incomplete, "w") as archive:
        archive.writestr("version.json", "{}")

    report = autofix.repair(server)
    assert len(report.applied) == 2
    assert yaml.safe_load(config.read_text(encoding="utf-8")) == {}
    assert (server.server_dir / "server.jar").exists()
    assert not incomplete.exists()


def test_analyze_extracts_paths_enum_literals_and_reinstall_hint():
    issues = autofix.analyze(CRASH_LOG.splitlines())
    kinds = [issue.kind for issue in issues]
    assert kinds == ["enum", "enum", "serialization"]
    assert issues[0].literal == "['HARD']"
    assert issues[0].choices == ("PEACEFUL", "EASY", "NORMAL", "HARD")
    assert issues[2].path == ("entities", "spawning", "filtered-entity-tag-nbt-paths")
    assert any(issue.kind == "reinstall" for issue in autofix.analyze([
        "java.util.zip.ZipException: invalid CEN header",
    ]))


def test_auto_fix_reads_latest_log_and_repairs_the_reported_crash(tmp_path):
    server = make_server(tmp_path)
    path = world_config(server)
    path.write_text(
        "entities:\n"
        "  behavior:\n"
        "    door-breaking-difficulty:\n"
        "      husk: '[''HARD'']'\n"
        "      vindicator: '[''NORMAL'', ''HARD'']'\n"
        "  spawning:\n"
        "    filtered-entity-tag-nbt-paths: '[''Pos'', ''Motion'', ''sleeping_pos'']'\n",
        encoding="utf-8")
    latest = write_latest_log(server, CRASH_LOG)

    report = autofix.auto_fix(server)

    assert report.sources == ("latest.log",)
    assert len(report.applied) == 3
    assert not report.needs_reinstall
    assert len([line for line in report.diagnoses if "Invalid" in line]) == 3
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    difficulties = data["entities"]["behavior"]["door-breaking-difficulty"]
    assert difficulties == {"husk": "HARD", "vindicator": "NORMAL"}
    assert data["entities"]["spawning"]["filtered-entity-tag-nbt-paths"] == [
        "Pos", "Motion", "sleeping_pos"]
    backups = list(path.parent.glob(f"{path.name}.{autofix.BACKUP_TAG}-*.bak"))
    assert len(backups) == 1
    assert "'[''HARD'']'" in backups[0].read_text(encoding="utf-8")
    # The log stays untouched: the fixer reads it, it doesn't rewrite history.
    assert latest.read_text(encoding="utf-8") == CRASH_LOG
    assert not autofix.auto_fix(server).changed


def test_auto_fix_accepts_console_lines_when_no_log_file_exists(tmp_path):
    server = make_server(tmp_path)
    path = world_config(server)
    path.write_text(
        "entities:\n"
        "  spawning:\n"
        "    filtered-entity-tag-nbt-paths: '[''Pos'', ''Motion'']'\n",
        encoding="utf-8")

    report = autofix.auto_fix(server, console_lines=CRASH_LOG.splitlines())

    assert report.sources == ("console",)
    assert len(report.applied) == 1
    assert yaml.safe_load(path.read_text(encoding="utf-8"))[
        "entities"]["spawning"]["filtered-entity-tag-nbt-paths"] == ["Pos", "Motion"]


def test_auto_fix_without_known_errors_keeps_unknown_lists(tmp_path):
    server = make_server(tmp_path)
    path = global_config(server)
    original = "a: '[''not a registry key'']'\n"
    path.write_text(original, encoding="utf-8")

    report = autofix.auto_fix(server, console_lines=["no errors here"])

    assert not report.changed
    assert path.read_text(encoding="utf-8") == original
    assert report.diagnoses == (
        "No known startup error found in the latest log or console.",)


def test_auto_fix_flags_incomplete_install_for_reinstall(tmp_path):
    server = make_server(tmp_path)
    report = autofix.auto_fix(server, console_lines=[
        "java.util.zip.ZipException: invalid CEN header (bad signature)",
    ])
    assert report.needs_reinstall
    assert any("files look incomplete" in line for line in report.diagnoses)


def test_full_config_scan_can_be_disabled_but_reported_errors_still_fixed(
        tmp_path, monkeypatch):
    server = make_server(tmp_path)
    path = global_config(server)
    reported = "anticheat:\n  list: '[''minecraft:damage'']'\n"
    extra = "other:\n  list: '[''minecraft:lodestone_tracker'']'\n"
    path.write_text(reported + extra, encoding="utf-8")
    write_latest_log(server, "org.spongepowered.configurate.serialize."
                             "SerializationException: [anticheat, list] of type X\n")
    build_settings(tmp_path, enabled=False, monkeypatch=monkeypatch)

    report = autofix.auto_fix(server)

    assert len(report.applied) == 1
    updated = path.read_text(encoding="utf-8")
    assert "minecraft:damage" in updated
    assert "'[''minecraft:lodestone_tracker'']'" in updated


def test_report_with_fix_keeps_diagnosis_and_reinstall_flag():
    report = autofix.Report(diagnoses=("issue",), needs_reinstall=True)
    updated = report.with_fix(autofix.Fix("server.jar", "Reinstalled"))
    assert len(updated.applied) == 1
    assert updated.diagnoses == ("issue",)
    assert updated.needs_reinstall


def test_auto_fix_repairs_textified_lists_after_getlist_null(tmp_path):
    """Purpur's silk-touch crash is a list saved as text, not a registry key."""
    folder = tmp_path / "srv"
    folder.mkdir(parents=True, exist_ok=True)
    server = PurpurServer(ServerConfig(
        "Purpur", "1.21.11", ServerType.PURPUR, ram_gb=2, id="srv", path=folder))
    path = server.config_file_path("purpur.yml")
    original = (
        "world-settings:\n"
        "  default:\n"
        "    gameplay-mechanics:\n"
        "      silk-touch:\n"
        "        enabled: false\n"
        "        spawner-lore: '[''Spawns a <mob>'']'\n"
        "        tools: '[''minecraft:iron_pickaxe'']'\n"
        "      other:\n"
        "        note: plain text\n"
    )
    path.write_text(original, encoding="utf-8")

    issues = autofix.analyze(NULL_LIST_LOG.splitlines())
    assert [issue.kind for issue in issues] == ["null-list"]

    report = autofix.auto_fix(server, console_lines=NULL_LIST_LOG.splitlines())

    assert len(report.applied) == 2
    assert not report.skipped
    assert any("getList()" in line for line in report.diagnoses)
    mechanics = yaml.safe_load(path.read_text(encoding="utf-8"))[
        "world-settings"]["default"]["gameplay-mechanics"]
    assert mechanics["silk-touch"]["spawner-lore"] == ["Spawns a <mob>"]
    assert mechanics["silk-touch"]["tools"] == ["minecraft:iron_pickaxe"]
    assert mechanics["silk-touch"]["enabled"] is False
    assert mechanics["other"]["note"] == "plain text"

    updated = path.read_text(encoding="utf-8")
    backups = list(path.parent.glob(f"{path.name}.{autofix.BACKUP_TAG}-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
    assert "spawner-lore: '[''Spawns a <mob>'']'" not in updated
    assert not autofix.auto_fix(
        server, console_lines=NULL_LIST_LOG.splitlines()).changed


@pytest.mark.asyncio
async def test_auto_fix_server_requires_a_stopped_server(tmp_path):
    server = make_server(tmp_path)
    server._set_state(ServerState.RUNNING)  # pylint: disable=protected-access
    with pytest.raises(ServerRunningError, match="Stop the server"):
        await sm.auto_fix_server(server)
