"""Manual server Auto fix: read the logs, diagnose the crash, repair the server.

The button collects the lines from ``logs/latest.log`` and from the live console,
extracts the known startup errors and applies only the narrow fixes those errors
point at. Config files are patched value by value (comments are preserved), with
a backup next to each edited file. Nothing is dumped wholesale and no server
setting is rewritten by this module.

No Qt imports: this runs in the asyncio bridge thread.
"""

from __future__ import annotations

import ast
import copy
import datetime
import logging
import os
import re
import shutil
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from mcsc_gui.core.user_settings import DEFAULT_AUTO_CONFIG_FIX, UserSettings

logger = logging.getLogger(__name__)

BACKUP_TAG = "crafty-autofix"
MAX_BACKUPS = 5
LOG_LINES = 4000
_RESOURCE_KEY = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_/.-]+$")
_PLAIN_KEY = re.compile(r"^[A-Za-z0-9_.-]+$")
_SERIALIZATION = re.compile(r"SerializationException:\s*\[([^\]]+)\]")
_ENUM = re.compile(
    r"Invalid enum constant provided, expected one of \[([^\]]+)\], "
    r"but got (\[[^\]]*\])")
_KEY = re.compile(r"Could not create a key from (\[[^\]]*\])")
# A YAML value kept as text (e.g. "['Spawns a <mob>']") makes Bukkit's
# getList() return null. Paper/Purpur then crash on the following .forEach().
_NULL_LIST = re.compile(
    r'because the return value of "?[\w.]+\.getList\(String, Object\)"? is null',
    re.IGNORECASE)
_REINSTALL = re.compile(
    r"(?:ZipException|InvalidJar|UnsupportedClassVersionError|"
    r"Could not load server jar|Error loading server)", re.IGNORECASE)
# Forge missing dependency: "Mod ID: 'jei', ... Requested by: '...', Expected range: '[...]', Actual version: '[MISSING]'"
_FORGE_MISSING_DEP = re.compile(
    r"Mod ID:\s*'(?P<dep>[a-zA-Z0-9_\-]+)'.*?"
    r"(?:Requested by:\s*'(?P<requester>[a-zA-Z0-9_\-]+)'.*?)?"
    r"Expected range:\s*'(?P<range>\[[^\]]+\)|\([^\)]+\)|[^\']+)'.*?"
    r"Actual version:\s*'\[MISSING\]'",
    re.IGNORECASE | re.DOTALL)
# "requires mezz_config [0.6.10,1.0.0) which is missing!"
_FORGE_REQUIRES_MISSING = re.compile(
    r"requires\s+(?P<dep>[a-zA-Z0-9_\-]+)\s+(?P<range>\[[^\]]+\]|\([^\)]+\)|[0-9][^,\s]*)?\s*(?:which is )?(?:missing|not found|not installed)",
    re.IGNORECASE)
# Fabric: "requires {modid @ [>=x]}" / "depends on modid"
_FABRIC_MISSING_DEP = re.compile(
    r"(?:requires|depends on)\s+\{?(?P<dep>[a-zA-Z0-9_\-]+)\s*@\s*(?P<range>\[[^\]]+\]|[^\}]+)\}?",
    re.IGNORECASE)


def autofix_enabled() -> bool:
    """False when the full config scan was turned off in App Settings."""
    value = UserSettings().user_settings.get("auto_config_fix", DEFAULT_AUTO_CONFIG_FIX)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


@dataclass(frozen=True)
class Issue:
    """One error recognized in the latest log or in the live console."""

    kind: str
    detail: str
    path: tuple[str, ...] = ()
    literal: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Evidence:
    """The two sources the Auto fix button reads."""

    latest_path: Path | None
    latest_lines: tuple[str, ...]
    console_lines: tuple[str, ...]


@dataclass(frozen=True)
class Fix:
    """One repair (or one issue that could not be repaired safely)."""

    filename: str
    message: str
    before: Any = None
    after: Any = None
    backup: Path | None = None
    skipped: bool = False


@dataclass(frozen=True)
class Report:
    """Result of one Auto fix pass."""

    fixes: tuple[Fix, ...] = ()
    diagnoses: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    needs_reinstall: bool = False

    @property
    def applied(self) -> tuple[Fix, ...]:
        return tuple(fix for fix in self.fixes if not fix.skipped)

    @property
    def skipped(self) -> tuple[Fix, ...]:
        return tuple(fix for fix in self.fixes if fix.skipped)

    @property
    def changed(self) -> bool:
        return bool(self.applied)

    def with_fix(self, fix: Fix) -> Report:
        """Return a copy of the report with one more applied fix."""
        return replace(self, fixes=self.fixes + (fix,))


def _literal_items(value: Any) -> list[str] | None:
    """Return the strings hidden in a stringified Python list, if it is one."""
    candidate = value
    if isinstance(candidate, list) and len(candidate) == 1:
        candidate = candidate[0]
    if not isinstance(candidate, str):
        return None
    text = candidate.strip()
    if len(text) < 2 or not (text.startswith("[") and text.endswith("]")):
        return None
    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(parsed, (list, tuple)):
        return None
    items: list[str] = []
    for item in parsed:
        if not isinstance(item, str):
            return None
        item = item.strip()
        if not item or any(char in item for char in "[]\r\n"):
            return None
        items.append(item)
    return items


def _wanted_list(value: Any) -> list[str] | None:
    """Return a stringified list whose entries are safe config scalars."""
    items = _literal_items(value)
    if items is None:
        return None
    if not all(_RESOURCE_KEY.match(item) or _PLAIN_KEY.match(item)
               for item in items):
        return None
    return items


def _value_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
        return value[0].strip()
    return ""


def _walk(data: dict[str, Any], prefix: tuple[str, ...] = ()):
    for key, value in data.items():
        path = prefix + (str(key),)
        yield path, value
        if isinstance(value, dict):
            yield from _walk(value, path)


def _set_path(data: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    current = data
    for part in path[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            return
        current = child
    current[path[-1]] = value


def _node_at(root: yaml.Node, path: tuple[str, ...]) -> yaml.Node | None:
    """YAML node at ``path``, used to patch only the broken value token."""
    node = root
    for part in path:
        if not isinstance(node, yaml.MappingNode):
            return None
        # PyYAML's safe_load keeps the last duplicate key: match that choice.
        found = None
        for key, value in node.value:
            if str(key.value) == part:
                found = value
        if found is None:
            return None
        node = found
    return node


def _backup(path: Path) -> Path:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(f"{path.name}.{BACKUP_TAG}-{stamp}.bak")
    shutil.copy2(path, backup)
    old = sorted(path.parent.glob(f"{path.name}.{BACKUP_TAG}-*.bak"))
    for extra in old[:-MAX_BACKUPS]:
        try:
            extra.unlink()
        except OSError:
            logger.warning("Can't prune old autofix backup %s", extra)
    return backup


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".crafty-tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _path_parts(text: str) -> tuple[str, ...]:
    return tuple(part.strip().strip("'\"") for part in text.split(",")
                 if part.strip())


def _path_matches(found: tuple[str, ...], wanted: tuple[str, ...]) -> bool:
    return bool(wanted) and found[:len(wanted)] == wanted


def analyze(lines: Iterable[str]) -> tuple[Issue, ...]:
    """Recognize the startup errors Breeze knows how to repair."""
    issues: list[Issue] = []
    seen: set[tuple[Any, ...]] = set()

    def add(issue: Issue) -> None:
        key = (issue.kind, issue.path, issue.literal, issue.detail)
        if key not in seen:
            seen.add(key)
            issues.append(issue)

    for raw in lines:
        line = str(raw)
        match = _SERIALIZATION.search(line)
        if match:
            path = _path_parts(match.group(1))
            add(Issue("serialization", "Invalid value at " + ".".join(path), path=path))
        match = _ENUM.search(line)
        if match:
            add(Issue(
                "enum", "Invalid enum value " + match.group(2),
                literal=match.group(2).strip(),
                choices=_path_parts(match.group(1))))
        match = _KEY.search(line)
        if match:
            add(Issue("key", "Invalid registry key " + match.group(1),
                      literal=match.group(1).strip()))
        if _NULL_LIST.search(line):
            add(Issue("null-list", "A config list is stored as text: the server's "
                                   "getList() returned null"))
        if _REINSTALL.search(line):
            add(Issue("reinstall", "The server files look incomplete or corrupt"))
    return tuple(issues)


def collect_evidence(server, console_lines: Iterable[str] | None = None) -> Evidence:
    """Read the latest log and the console output of one server."""
    latest = Path(server.server_dir) / "logs" / "latest.log"
    latest_lines: tuple[str, ...] = ()
    if latest.is_file():
        try:
            latest_lines = tuple(
                latest.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_LINES:])
        except OSError as exc:
            logger.warning("Auto fix couldn't read %s: %s", latest, exc)
    source = console_lines if console_lines is not None else getattr(server, "output", ())
    console = tuple(str(line).rstrip("\r\n") for line in source)[-LOG_LINES:]
    return Evidence(latest if latest_lines else None, latest_lines, console)


def _describe(evidence: Evidence, issues: tuple[Issue, ...]) -> tuple[str, ...]:
    if not issues:
        return ("No known startup error found in the latest log or console.",)
    diagnoses = [
        f"Read {len(evidence.latest_lines)} lines from latest.log and "
        f"{len(evidence.console_lines)} from the console."
    ]
    diagnoses.extend(issue.detail for issue in issues)
    return tuple(diagnoses)


def _enum_choice(value: Any, issues: tuple[Issue, ...]) -> str | None:
    """The scalar an enum setting should have, if a log line proves it is broken."""
    text = _value_text(value)
    if not text:
        return None
    for issue in issues:
        if issue.kind != "enum" or issue.literal.strip() != text:
            continue
        items = _literal_items(value) or []
        wanted = [choice for choice in issue.choices if choice in items]
        if wanted:
            return wanted[0]
        return items[0] if items else None
    return None


def _replacement(value: Any, path: tuple[str, ...],
                 issues: tuple[Issue, ...], *, scan_all: bool = True,
                 fix_all_lists: bool = False) -> Any | None:
    """Return the safe value to write, or ``None`` when there is no proof."""
    items = _literal_items(value)
    if items is None:
        return None
    scalar = _enum_choice(value, issues)
    if scalar is not None:
        return scalar
    if fix_all_lists:
        # The log proved getList() returned null, so every textified list is a
        # candidate - including free-text values like "['Spawns a <mob>']"
        # that the registry-key check would otherwise leave as a string.
        return items
    if scan_all and _wanted_list(value) is not None:
        return items
    if any(issue.kind in ("serialization", "key")
           and _path_matches(path, issue.path) for issue in issues):
        return items
    if any(issue.literal and _value_text(value) == issue.literal.strip()
           for issue in issues):
        return items
    return None


def _render(value: Any) -> str:
    text = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True).strip()
    # PyYAML adds an explicit document end marker for plain scalar strings.
    if text.endswith("\n..."):
        text = text[:-4].rstrip()
    return text


def _fix_yaml(path: Path, filename: str, issues: tuple[Issue, ...] = (), *,
              scan_all: bool = True,
              fix_all_lists: bool = False) -> tuple[list[Fix], dict[str, Any] | None]:
    """Repair one YAML config by splicing only the broken value tokens.

    ``safe_dump`` would discard every comment in a generated Paper/Purpur file,
    so detection uses ``safe_load`` while the edit uses node marks from
    ``compose``. Replacements run back-to-front to keep offsets valid.
    """
    original = path.read_text(encoding="utf-8")
    if not original.strip():
        backup = _backup(path)
        _atomic_write(path, "{}\n")
        return [Fix(filename, "Rebuilt an empty YAML config", after={}, backup=backup)], {}

    data = yaml.safe_load(original)
    if not isinstance(data, dict):
        return [Fix(filename, "Skipped: YAML root is not a map", skipped=True)], None
    root = yaml.compose(original)
    if not isinstance(root, yaml.MappingNode):
        return [Fix(filename, "Skipped: can't locate YAML values", skipped=True)], None

    fixes: list[Fix] = []
    edits: list[tuple[int, int, str]] = []
    expected = copy.deepcopy(data)
    for key_path, value in list(_walk(data)):
        replacement = _replacement(value, key_path, issues, scan_all=scan_all,
                                   fix_all_lists=fix_all_lists)
        if replacement is None:
            continue
        node = _node_at(root, key_path)
        if node is None:
            continue
        edits.append((node.start_mark.index, node.end_mark.index, _render(replacement)))
        _set_path(expected, key_path, replacement)
        fixes.append(Fix(
            filename, f"Fixed {'.'.join(key_path)}", before=value, after=replacement))
    if not fixes:
        return [], None

    backup = _backup(path)
    updated = original
    for start, end, replacement in sorted(edits, key=lambda edit: edit[0], reverse=True):
        updated = updated[:start] + replacement + updated[end:]
    _atomic_write(path, updated)
    try:
        check = yaml.safe_load(updated)
        if check != expected:
            raise ValueError("verification failed")
    except (OSError, yaml.YAMLError, ValueError):
        shutil.copy2(backup, path)
        for fix in fixes:
            object.__setattr__(fix, "skipped", True)
        logger.warning("Rolled back autofix of %s after verification failed", path)
        return fixes, None
    for fix in fixes:
        object.__setattr__(fix, "backup", backup)
    return fixes, check


def _fix_properties(path: Path, filename: str, server) -> list[Fix]:
    original = path.read_text(encoding="utf-8")
    kept: list[str] = []
    seen: set[str] = set()
    fixes: list[Fix] = []
    default_port = int(getattr(server.config, "port", 25565))
    for line in original.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            kept.append(line)
            continue
        key, separator, value = line.partition("=")
        if not separator:
            kept.append(line)
            continue
        key = key.strip()
        if key in seen:
            fixes.append(Fix(filename, f"Removed duplicate {key}", before=line))
            continue
        seen.add(key)
        if key == "server-port":
            try:
                port = int(value.strip())
            except ValueError:
                port = 0
            if not 1 <= port <= 65535:
                line = f"server-port={default_port}"
                fixes.append(Fix(filename, "Fixed invalid server-port",
                                 before=value, after=str(default_port)))
        kept.append(line)
    if not fixes:
        return []
    updated = "\n".join(kept) + ("\n" if original.endswith("\n") else "")
    backup = _backup(path)
    _atomic_write(path, updated)
    for fix in fixes:
        object.__setattr__(fix, "backup", backup)
    return fixes


def _fix_stale_jars(root: Path, server) -> list[Fix]:
    fixes: list[Fix] = []
    for suffix in (".part", ".tmp"):
        for temporary in sorted(root.glob(f"*{suffix}")):
            target = temporary.with_suffix("")
            name = temporary.name
            if target.suffix.lower() != ".jar":
                continue  # never touch Modrinth's own .modrinth.tmp staging files
            if target.exists():
                temporary.unlink(missing_ok=True)
                fixes.append(Fix(name, "Removed a stale download temp file"))
                continue
            if zipfile.is_zipfile(temporary):
                os.replace(temporary, target)
                fixes.append(Fix(name, "Recovered an interrupted jar download",
                                 after=target.name))
            else:
                temporary.unlink(missing_ok=True)
                fixes.append(Fix(name, "Removed a corrupt download temp file"))
    return fixes


def repair(server, *, issues: tuple[Issue, ...] = (), scan_all: bool = True) -> Report:
    """Repair known-bad values in one server. Never raises to the caller."""
    fixes: list[Fix] = []
    root = Path(server.server_dir)
    # A getList() null proves that textified lists are being read as scalars.
    # That is wider than the registry-key scan and needs no user setting.
    fix_all_lists = any(issue.kind == "null-list" for issue in issues)
    for filename in server.CONFIG_FILES:
        path = server.config_file_path(filename)
        if not path.is_file():
            continue
        try:
            if path.suffix.lower() in (".yml", ".yaml"):
                repaired, _ = _fix_yaml(path, filename, issues, scan_all=scan_all,
                                        fix_all_lists=fix_all_lists)
                fixes.extend(repaired)
            elif path.suffix.lower() == ".properties":
                fixes.extend(_fix_properties(path, filename, server))
        except (OSError, ValueError, yaml.YAMLError) as exc:
            logger.warning("Autofix skipped %s: %s", path, exc)
            fixes.append(Fix(filename, f"Skipped: {exc}", skipped=True))
    try:
        fixes.extend(_fix_stale_jars(root, server))
    except OSError as exc:
        logger.warning("Autofix skipped stale jar cleanup: %s", exc)
        fixes.append(Fix("server folder", f"Skipped: {exc}", skipped=True))
    for fix in fixes:
        (logger.warning if fix.skipped else logger.info)(
            "[auto-fix] %s: %s", fix.filename, fix.message)
    return Report(tuple(fixes))


def auto_fix(server, console_lines: Iterable[str] | None = None) -> Report:
    """Run the whole button action: read both sources, diagnose and repair."""
    evidence = collect_evidence(server, console_lines)
    issues = analyze((*evidence.latest_lines, *evidence.console_lines))
    diagnoses = _describe(evidence, issues)
    sources = []
    if evidence.latest_lines:
        sources.append("latest.log")
    if evidence.console_lines:
        sources.append("console")
    report = repair(server, issues=issues, scan_all=autofix_enabled())
    for diagnosis in diagnoses:
        logger.info("[auto-fix] %s: %s", getattr(server.config, "name", server.id), diagnosis)
    return replace(
        report,
        diagnoses=diagnoses,
        sources=tuple(sources),
        needs_reinstall=any(issue.kind == "reinstall" for issue in issues))
