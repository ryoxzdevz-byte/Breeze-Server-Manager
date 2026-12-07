"""Flat, grouped options for the guided configuration editor.

The old editor showed one file and its raw tree at a time. This module reads
every modifiable server config file (the same whitelist pymcsc exposes through
``CONFIG_FILES``, so plugin/mod configs are never included), flattens nested
YAML/TOML keys and classifies them by what they do. The UI can then show one
page with small, labelled sections instead of forcing the user to expand trees.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mcsc import MinecraftServer

from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.config_files import config_file_title
from mcsc_gui.ui.config_help import description
from mcsc_gui.ui.config_model import BOOL, infer_property, type_of
from mcsc_gui.core.server_manager import config_file_exists
from mcsc_gui.ui.server_setting_specs import GROUPS as SETTINGS_GROUPS

# One guided page, many sections. Order is also the order shown in the UI.
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("GENERAL", "General", "tune"),
    ("WORLD", "World & chunks", "terrain"),
    ("RENDER", "Render & distance", "eye-outline"),
    ("REDSTONE", "Redstone", "flash"),
    ("MOBS", "Mobs & spawning", "paw"),
    ("PERFORMANCE", "Performance", "speedometer"),
    ("NETWORK", "Network", "lan"),
    ("RCON", "RCON", "console"),
    ("ANTICHEAT", "Safety & anti-cheat", "shield-outline"),
    ("MESSAGES", "Messages", "message-text-outline"),
    ("OTHER", "Other options", "puzzle-outline"),
)

SECTION_TITLES = {key: title for key, title, _icon in SECTIONS}

REDSTONE_CHOICES: tuple[str, ...] = ("VANILLA", "ALT", "EIGENCRAFT")
RCON_FILE = "server.properties"

# Legacy spellings that control the same setting. Only the modern key is shown
# in the guided editor; the raw file still keeps both keys untouched.
# The canonical spelling matches player_records.whitelist_enabled().
KEY_ALIASES: dict[str, dict[str, str]] = {
    RCON_FILE: {"white-list": "whitelist"},
}

# Keys offered even before the server has generated the file. They cover the
# requests that cannot be guessed from an empty config: RCON, whitelist and the
# vanilla-redstone switch on Paper/Purpur.
SEED_KEYS: tuple[tuple[str, tuple[str, ...], Any], ...] = (
    (RCON_FILE, ("enable-rcon",), False),
    (RCON_FILE, ("rcon.port",), "25575"),
    (RCON_FILE, ("rcon.password",), ""),
    (RCON_FILE, ("whitelist",), False),
    (RCON_FILE, ("view-distance",), "10"),
    (RCON_FILE, ("simulation-distance",), "10"),
)

# These keys are already edited somewhere else: Server Settings (GROUPS), the
# MOTD card with its live preview, or Breeze's own player-tracking integration.
# Showing them here too was confusing and made two controls fight over one file.
MANAGED_KEYS: frozenset[str] = frozenset(
    {spec.key for group in SETTINGS_GROUPS for spec in group.specs}
    | {"motd", "enable-query", "query.port"}
)


@dataclass(frozen=True)
class GuidedOption:
    """One editable value, with the real file/path it belongs to."""

    filename: str
    path: tuple[str, ...]
    value: Any
    section: str
    kind: str

    @property
    def key(self) -> str:
        return self.path[-1] if self.path else ""

    @property
    def dotted(self) -> str:
        return ".".join(self.path)

    @property
    def source(self) -> str:
        return config_file_title(self.filename)

    def help_text(self, server_type: int | None = None) -> str:
        return description(self.filename, self.dotted, server_type)


def _redstone_file(server: MinecraftServer) -> str | None:
    """File where Paper/Purpur keep their per-world redstone implementation."""
    for filename in ("config/paper-world-defaults.yml",
                     "config/purpur-world-defaults.yml",
                     "config/folia-world-defaults.yml"):
        if filename in server.CONFIG_FILES:
            return filename
    return None


def _seed_options(server: MinecraftServer) -> list[GuidedOption]:
    seeds = list(SEED_KEYS)
    redstone = _redstone_file(server)
    if redstone is not None:
        seeds.append((redstone, ("misc", "redstone-implementation"), "VANILLA"))
    options: list[GuidedOption] = []
    for filename, path, default in seeds:
        if filename not in server.CONFIG_FILES or path[-1] in MANAGED_KEYS:
            continue
        options.append(GuidedOption(
            filename=filename, path=path, value=default,
            section=classify(filename, path), kind=type_of(default)))
    return options


def classify(filename: str, path: tuple[str, ...]) -> str:
    """Section id for an option; keyword-based so fork-specific keys work too."""
    key = path[-1].lower() if path else ""
    full = f"{filename.lower()}.{'.'.join(path).lower()}"

    if "rcon" in full:
        return "RCON"
    if any(word in full for word in ("redstone", "piston", "observer", "hopper",
                                     "comparator", "repeater", "diode")):
        return "REDSTONE"
    if any(word in full for word in ("anti-cheat", "anticheat", "cheat", "kick",
                                     "ban", "whitelist", "white-list", "enforce",
                                     "bungeecord", "proxy", "verify")):
        return "ANTICHEAT"
    if "motd" in full or any(word in key for word in ("message", "motd", "brand",
                                                      "chat", "announce")):
        return "MESSAGES"
    if any(word in full for word in ("render", "view-distance", "chunk",
                                     "simulation-distance", "tick-distance")):
        return "RENDER"
    if any(word in key for word in ("spawn", "mob", "animal", "monster",
                                    "villager", "despawn", "entity", "nether")):
        return "MOBS"
    if any(word in key for word in ("port", "network", "compression", "query",
                                    " TCP", "udp", "timeout", "rate-limit")):
        return "NETWORK"
    if any(word in full for word in ("thread", "cache", "optimize", "performance",
                                     "tick", "gc", "memory", "async")):
        return "PERFORMANCE"
    if any(word in key for word in ("world", "spawn-protection", "difficulty",
                                    "gamemode", "hardcore", "pvp", "seed",
                                    "allow-flight", "command-block")):
        return "WORLD"
    return "GENERAL"


def canonical_path(filename: str, path: tuple[str, ...]) -> tuple[str, ...]:
    """Modern spelling of ``path``, so aliases never produce a second row."""
    if not path:
        return path
    canonical = KEY_ALIASES.get(filename, {}).get(path[-1])
    if canonical is None:
        return path
    return path[:-1] + (canonical,)


def is_editable_scalar(value: Any) -> bool:
    """Only values with a lossless single-line control belong in the editor."""
    return isinstance(value, (bool, int, float, str))


def flatten(data: Any, prefix: tuple[str, ...] = (), *, properties: bool = False):
    """Yield ``(path, typed_value)`` for every editable scalar in nested data.

    Lists and dicts are deliberately skipped: showing ``str(a_list)`` in a text
    box and saving it back turns YAML sequences into strings, which makes Paper
    and Purpur fail to deserialize registry-key sets on the next start.
    """
    if not isinstance(data, dict):
        return
    for key, value in data.items():
        path = prefix + (str(key),)
        if isinstance(value, dict):
            yield from flatten(value, path, properties=properties)
        elif is_editable_scalar(value):
            if properties and isinstance(value, str):
                value = infer_property(value)
            yield path, value


def collect(server: MinecraftServer) -> tuple[list[GuidedOption], dict[str, Any]]:
    """Read all editable files and return flattened options plus raw data by file.

    Known legacy aliases (``white-list``/``whitelist``) are collapsed into one
    modern option, while the returned raw data still contains every original key.
    """
    raw: dict[str, Any] = {}
    for filename in server.CONFIG_FILES:
        if not config_file_exists(server, filename):
            continue
        try:
            raw[filename] = server.read_config(filename)
        except (OSError, ValueError):
            continue

    # Priority: 0 = real modern key, 1 = real legacy alias, 2 = seeded default.
    # A real value always wins over a seed, and the modern spelling always wins
    # over its legacy alias regardless of the order in the file.
    found: dict[tuple[str, tuple[str, ...]], tuple[int, GuidedOption]] = {}
    for filename, data in raw.items():
        for path, value in flatten(data, properties=filename.endswith(".properties")):
            if path[-1] in MANAGED_KEYS:
                # Server Settings / MOTD card / Breeze integration own these.
                continue
            canonical = canonical_path(filename, path)
            if canonical[-1] in MANAGED_KEYS:
                continue
            option = GuidedOption(
                filename=filename, path=canonical, value=value,
                section=classify(filename, canonical), kind=type_of(value))
            identity = (filename, canonical)
            priority = 0 if canonical == path else 1
            previous = found.get(identity)
            if previous is None or priority < previous[0]:
                found[identity] = (priority, option)

    for option in _seed_options(server):
        identity = (option.filename, option.path)
        if identity not in found:
            # The file may exist with other keys but not this one. Offer the
            # documented default so RCON, whitelist and vanilla redstone are
            # always reachable, even before the server generates the file.
            found[identity] = (2, option)

    options = sorted((option for _priority, option in found.values()), key=lambda o: (
        [s[0] for s in SECTIONS].index(o.section), o.source, o.dotted.casefold()))
    return options, raw


def get_path(data: Any, path: tuple[str, ...]) -> Any:
    """Read a nested key; ``None`` when any parent is missing."""
    current = data
    for part in path:
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def set_path(data: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    """Write a nested key, creating missing dict parents."""
    if not path:
        return
    current = data
    for part in path[:-1]:
        child = current.get(part)
        if not isinstance(child, dict):
            child = {}
            current[part] = child
        current = child
    current[path[-1]] = value


def to_property_text(value: Any) -> str:
    """Java properties files always store strings."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def section_label(section: str) -> str:
    return _(SECTION_TITLES.get(section, section))
