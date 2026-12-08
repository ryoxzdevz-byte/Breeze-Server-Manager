"""Discover the editable configuration files of the installed mods.

Mods do not publish their config paths in a standard place, so Breeze matches
the files under ``config/`` (and Forge's per-world ``serverconfig/``) against
the mod ids found inside each jar, then against the project/title and file name.
Anything left over is still listed under "Other config files", so no editable
setting is hidden.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from breeze_core import MinecraftServer

from breeze.core import modrinth

# ConfigEditorPage can read and write exactly these formats.
SUPPORTED_SUFFIXES = frozenset({".toml", ".properties", ".yml", ".yaml", ".json"})
CONFIG_ROOTS = ("config", "serverconfig", "world/serverconfig")

# Reading mod ids means opening every jar: keep the result until the jar file
# changes. Discovery is cached too, so leaving and reopening Mod config (or any
# refresh event) doesn't re-read hundreds of jars.
_ID_CACHE: dict[tuple[str, int, int], frozenset[str]] = {}
_DISCOVER_CACHE: dict[tuple[str, str], tuple[tuple, tuple["ModConfigEntry", ...]]] = {}
_MAX_CACHE = 512


@dataclass(frozen=True)
class ModConfigEntry:
    """One mod and the config files that belong to it."""

    name: str
    files: tuple[str, ...]
    project_id: str = ""
    file_name: str = ""


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).casefold())


def _tokens(text: str) -> set[str]:
    return {token for token in re.split(r"[^a-z0-9]+", str(text).casefold())
            if len(token) >= 3}


def _display_name(addon: modrinth.InstalledAddon) -> str:
    """A readable mod name: project title, or the jar name without its version."""
    if addon.project_title:
        return addon.project_title
    stem = Path(addon.file_name).stem
    name = re.split(
        r"[-_ ](?:v?\d|forge|fabric|neoforge|quilt|paper|spigot|bukkit|server|"
        r"universal|mc\d)", stem, maxsplit=1, flags=re.IGNORECASE)[0]
    return name.replace("_", " ").strip() or stem


def _jar_mod_ids(path: Path) -> set[str]:
    """Mod ids declared inside a Forge/Fabric/Quilt/NeoForge jar (cached by file)."""
    try:
        stat = path.stat()
    except OSError:
        return set()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _ID_CACHE.get(key)
    if cached is not None:
        return set(cached)
    ids = _read_jar_mod_ids(path)
    if len(_ID_CACHE) >= _MAX_CACHE:
        _ID_CACHE.clear()
    _ID_CACHE[key] = frozenset(ids)
    return ids


def _read_jar_mod_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    try:
        with zipfile.ZipFile(path) as jar:
            names = set(jar.namelist())
            for metadata in ("META-INF/mods.toml", "META-INF/neoforge.mods.toml"):
                if metadata not in names:
                    continue
                text = jar.read(metadata).decode("utf-8", "replace")
                ids.update(re.findall(r'(?m)^\s*modId\s*=\s*["\']([^"\']+)', text))
            for metadata, keys in (
                    ("fabric.mod.json", ("id",)),
                    ("quilt.mod.json", ("id",)),
            ):
                if metadata not in names:
                    continue
                try:
                    data = json.loads(jar.read(metadata).decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                for key in keys:
                    value = data.get(key)
                    if isinstance(value, str) and value:
                        ids.add(value)
                loader = data.get("quilt_loader")
                if isinstance(loader, dict) and isinstance(loader.get("id"), str):
                    ids.add(loader["id"])
    except (OSError, zipfile.BadZipFile, KeyError):
        return ids
    return {value.strip() for value in ids if value and value.strip()}


def editable_config_files(server: MinecraftServer) -> list[str]:
    """Every existing config file Breeze can edit, relative to the server folder."""
    root = server.server_dir.resolve()
    found: list[str] = []
    for folder in CONFIG_ROOTS:
        base = (root / folder).resolve()
        if not base.is_dir() or not base.is_relative_to(root):
            continue
        for path in base.rglob("*"):
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
                found.append(path.relative_to(root).as_posix())
    return sorted(set(found), key=str.casefold)


def is_editable_config(server: MinecraftServer, filename: str) -> bool:
    """Whether ``filename`` is a real config file inside an allowed config folder."""
    root = server.server_dir.resolve()
    try:
        path = (root / filename).resolve()
    except (OSError, ValueError):
        return False
    if path.suffix.lower() not in SUPPORTED_SUFFIXES or not path.is_file():
        return False
    return any(
        path.is_relative_to((root / folder).resolve())
        for folder in CONFIG_ROOTS
    )


def _matches(filename: str, identifiers: set[str]) -> bool:
    if not identifiers:
        return False
    relative = filename.split("/", 1)[-1] if "/" in filename else filename
    for part in Path(relative).parts:
        normalized = _normal(part)
        if normalized in identifiers:
            return True
        if _tokens(part) & identifiers:
            return True
    return False


def _identifiers(addon: modrinth.InstalledAddon) -> set[str]:
    values = {_normal(addon.project_title), _normal(Path(addon.file_name).stem)}
    values.update(_jar_mod_ids(addon.path))
    values.update(_tokens(addon.project_title))
    values.discard("")
    return values


def _signature(server: MinecraftServer) -> tuple:
    """Cheap fingerprint of the mod jars and config file names discovery uses."""
    root = server.server_dir.resolve()
    parts: list[tuple] = []
    mods = modrinth.addon_dir(server.config.server_type, root, "mod")
    try:
        for path in mods.iterdir():
            if path.is_file() and path.suffix.lower() in {".jar", ".zip"}:
                stat = path.stat()
                parts.append(("mod", path.name, stat.st_mtime_ns, stat.st_size))
    except OSError:
        pass
    for folder in CONFIG_ROOTS:
        base = (root / folder).resolve()
        if not base.is_dir() or not base.is_relative_to(root):
            continue
        try:
            for path in base.rglob("*"):
                if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
                    parts.append(("config", path.relative_to(root).as_posix()))
        except OSError:
            continue
    return tuple(sorted(parts))


def cached(server: MinecraftServer) -> list[ModConfigEntry] | None:
    """The cached discovery result, when the jars and config files are unchanged.

    Lets the Mod config page paint its rows on the first frame (no loading
    flicker) after the list has been discovered once.
    """
    key = (str(server.id), str(server.server_dir.resolve()))
    entry = _DISCOVER_CACHE.get(key)
    if entry is None:
        return None
    try:
        signature = _signature(server)
    except OSError:
        return None
    if entry[0] != signature:
        return None
    return list(entry[1])


def discover(server: MinecraftServer) -> list[ModConfigEntry]:
    """Group the editable config files by the installed mod that owns them.

    The expensive part (opening mod jars) is cached, and a whole result is
    reused while the jars and config file names are unchanged.
    """
    key = (str(server.id), str(server.server_dir.resolve()))
    try:
        signature = _signature(server)
    except OSError:
        signature = None
    cached = _DISCOVER_CACHE.get(key)
    if cached is not None and cached[0] == signature:
        return list(cached[1])
    entries = _discover(server)
    if signature is not None:
        if len(_DISCOVER_CACHE) >= 64:
            _DISCOVER_CACHE.clear()
        _DISCOVER_CACHE[key] = (signature, tuple(entries))
    return entries


def _discover(server: MinecraftServer) -> list[ModConfigEntry]:
    configs = editable_config_files(server)
    if not configs:
        return []
    entries: list[ModConfigEntry] = []
    used: set[str] = set()
    for addon in modrinth.installed(server, "mod"):
        identifiers = _identifiers(addon)
        files = tuple(
            filename for filename in configs
            if filename not in used and _matches(filename, identifiers)
        )
        if not files:
            continue
        used.update(files)
        entries.append(ModConfigEntry(
            name=_display_name(addon), files=files,
            project_id=addon.project_id, file_name=addon.file_name))
    remaining = tuple(filename for filename in configs if filename not in used)
    if remaining:
        entries.append(ModConfigEntry(name="Other config files", files=remaining))
    return entries
