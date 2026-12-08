"""Local player records: whitelist, operators, bans and known UUIDs.

The GUI reads the vanilla JSON files in the server folder (``usercache.json``,
``whitelist.json``, ``ops.json``, ``banned-players.json`` and
``banned-ips.json``) to show one card per player. While a server is running the
files must not be edited: :func:`run_player_action` sends the matching vanilla
console command instead. All blocking work is meant to run through
``ui.tasks.run_blocking``; :func:`run_player_action` is awaited in the asyncio
bridge through ``ui.tasks.run_task``.
"""

from __future__ import annotations

import ipaddress
import re
import string
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from breeze_core.files import read_config_file, write_config_file

from breeze.core import server_manager
from breeze.core.translations import translate as _

NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{1,16}$")

USERCACHE = "usercache.json"
WHITELIST = "whitelist.json"
OPS = "ops.json"
BANNED_PLAYERS = "banned-players.json"
BANNED_IPS = "banned-ips.json"
PROPERTIES = "server.properties"

AVATAR_TEMPLATE = "https://crafatar.com/avatars/{uuid}?size=64&overlay"

# Action names used by the UI, mapped to the vanilla console command template.
# ``{reason}`` is either empty or starts with a space.
PLAYER_ACTIONS: dict[str, str] = {
    "add_whitelist": "whitelist add {value}",
    "remove_whitelist": "whitelist remove {value}",
    "grant_op": "op {value}",
    "revoke_op": "deop {value}",
    "ban_player": "ban {value}{reason}",
    "unban_player": "pardon {value}",
    "ban_ip": "ban-ip {value}{reason}",
    "unban_ip": "pardon-ip {value}",
}


@dataclass(frozen=True)
class PlayerRecord:
    """Everything the UI knows about one player."""

    name: str
    uuid: str | None
    online: bool
    op: bool
    whitelisted: bool
    banned: bool
    avatar_url: str | None


# ------------------------------------------------------------- file helpers


def _path(server: Any, filename: str) -> Path:
    factory = getattr(server, "config_file_path", None)
    if callable(factory):
        try:
            return Path(factory(filename))
        except (TypeError, ValueError):
            pass
    return Path(server.server_dir) / filename


def _read_json(server: Any, filename: str, default: Any) -> Any:
    reader = getattr(server, "read_config", None)
    try:
        data = reader(filename) if callable(reader) else read_config_file(_path(server, filename))
    except (OSError, ValueError, TypeError):
        return default
    return data if isinstance(data, type(default)) else default


def _json_list(server: Any, filename: str) -> list[Any]:
    """Read a vanilla JSON list (also accepts the old ``{"players": [...]}`` form)."""
    data = _read_json(server, filename, [])
    if isinstance(data, dict):
        for key in ("players", "ips", "entries"):
            if isinstance(data.get(key), list):
                return data[key]
        return []
    return data


def _write_json(server: Any, filename: str, entries: list[Any]) -> None:
    writer = getattr(server, "write_config", None)
    if callable(writer):
        writer(filename, entries)
        return
    path = _path(server, filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_config_file(path, entries)


def _properties(server: Any) -> dict[str, str]:
    reader = getattr(server, "read_properties", None)
    try:
        data = reader() if callable(reader) else read_config_file(
            _path(server, PROPERTIES))
        return dict(data or {})
    except (OSError, ValueError, TypeError):
        return {}


def _write_properties(server: Any, values: dict[str, str]) -> None:
    writer = getattr(server, "write_properties", None)
    if callable(writer):
        writer(values)
        return
    path = _path(server, PROPERTIES)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_config_file(path, values)


def _entry_name(entry: Any) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        for key in ("name", "player", "username"):
            if entry.get(key):
                return str(entry[key]).strip()
    return ""


def _entry_uuid(entry: Any) -> str:
    if isinstance(entry, dict):
        for key in ("uuid", "UUID", "id"):
            if entry.get(key):
                return str(entry[key]).strip()
    return ""


def _entry_ip(entry: Any) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        for key in ("ip", "address"):
            if entry.get(key):
                return str(entry[key]).strip()
    return ""


def _dashed_uuid(uuid: str) -> str:
    """Keep the UUID casing of the file, but use the dashed display form."""
    raw = (uuid or "").strip()
    compact = raw.replace("-", "")
    if len(compact) == 32 and set(compact) <= set(string.hexdigits):
        return f"{compact[:8]}-{compact[8:12]}-{compact[12:16]}-{compact[16:20]}-{compact[20:]}"
    return raw


def avatar_url(uuid: str) -> str | None:
    """Crafatar face URL for a Mojang UUID (compact or dashed)."""
    dashed = _dashed_uuid(uuid)
    return AVATAR_TEMPLATE.format(uuid=dashed) if dashed else None


def is_offline_uuid(uuid: str) -> bool:
    """True for the name-derived v3 UUID of an offline-mode server.

    Crafatar only knows Mojang accounts: asking it for an offline UUID returns
    no face. Those players must be resolved by name instead, otherwise their
    real skin never loads while name-squatting bot accounts do.
    """
    dashed = _dashed_uuid(uuid)
    version = dashed[14:15] if len(dashed) >= 15 else ""
    return version.lower() == "3"


def _avatar(uuid: str) -> str | None:
    return None if is_offline_uuid(uuid) else avatar_url(uuid)


def _uuid_for(server: Any, name: str) -> str:
    """UUID already known for ``name`` (used when writing a new list entry)."""
    wanted = name.casefold()
    for filename in (USERCACHE, WHITELIST, OPS, BANNED_PLAYERS):
        for entry in _json_list(server, filename):
            if _entry_name(entry).casefold() == wanted and _entry_uuid(entry):
                return _entry_uuid(entry)
    return ""


# ------------------------------------------------------------- validation


def validate_name(name: str) -> str:
    """Trim and validate a Minecraft player name (1-16 letters/digits/_)."""
    value = (name or "").strip()
    if not NAME_PATTERN.fullmatch(value):
        raise ValueError(_("Player name must be 1 to 16 letters, digits or underscores"))
    return value


def validate_address(address: str) -> str:
    """Validate an IP address or CIDR network, preserving the typed text."""
    value = (address or "").strip()
    if not value:
        raise ValueError(_("Enter an IP address"))
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError:
        pass
    try:
        ipaddress.ip_network(value, strict=False)
        return value
    except ValueError:
        raise ValueError(_("Invalid IP address or network")) from None


def _validate_target(value: str, *, allow_name: bool = False) -> str:
    """ip-address (optionally a player name, for a console ban-ip command)."""
    text = (value or "").strip()
    try:
        return validate_address(text)
    except ValueError:
        pass
    if allow_name and NAME_PATTERN.fullmatch(text):
        return text
    raise ValueError(_("Enter a valid IP address") + (" " + _("or player name")
                                                     if allow_name else ""))


# ---------------------------------------------------------- server.properties


def whitelist_enabled(server: Any) -> bool:
    """Whether ``server.properties`` turns the whitelist on (modern or legacy key)."""
    properties = _properties(server)
    for key in ("whitelist", "white-list"):
        if key in properties:
            return str(properties[key]).strip().lower() == "true"
    return False


def set_whitelist_enabled(server: Any, enabled: bool) -> None:
    """Change only the whitelist key, keeping every other property as it is."""
    properties = _properties(server)
    key = "white-list" if "white-list" in properties and "whitelist" not in properties \
        else "whitelist"
    properties[key] = "true" if enabled else "false"
    _write_properties(server, properties)


# ------------------------------------------------------------------ listing


def list_players(server: Any, online_names: Iterable[str] = ()) -> list[PlayerRecord]:
    """Merge every local player list and the online names, sorted by name."""
    online: dict[str, str] = {}
    for name in online_names or ():
        text = str(name).strip()
        if text:
            online.setdefault(text.casefold(), text)
    records: dict[str, PlayerRecord] = {}

    def remember(name: str, uuid: str = "") -> PlayerRecord:
        name = (name or "").strip()
        key = name.casefold()
        record = records.get(key)
        if record is None:
            dashed = _dashed_uuid(uuid)
            record = PlayerRecord(name, dashed or None, False, False, False, False,
                                  _avatar(uuid))
            records[key] = record
        elif uuid and record.uuid is None:
            dashed = _dashed_uuid(uuid)
            record = replace(record, uuid=dashed or None, avatar_url=_avatar(uuid))
            records[key] = record
        return record

    def mark(name: str, field: str, uuid: str = "") -> None:
        record = remember(name, uuid)
        if not getattr(record, field):
            records[record.name.casefold()] = replace(record, **{field: True})

    for entry in _json_list(server, USERCACHE):
        name = _entry_name(entry)
        if name:
            remember(name, _entry_uuid(entry))
    for entry in _json_list(server, WHITELIST):
        if _entry_name(entry):
            mark(_entry_name(entry), "whitelisted", _entry_uuid(entry))
    for entry in _json_list(server, OPS):
        if _entry_name(entry):
            mark(_entry_name(entry), "op", _entry_uuid(entry))
    for entry in _json_list(server, BANNED_PLAYERS):
        if _entry_name(entry):
            mark(_entry_name(entry), "banned", _entry_uuid(entry))
    for name in online.values():
        mark(name, "online")

    return sorted(records.values(), key=lambda record: record.name.casefold())


# ----------------------------------------------------------------- mutations


def add_whitelist(server: Any, name: str) -> None:
    """Add a player to whitelist.json (no-op if already there)."""
    name = validate_name(name)
    entries = _json_list(server, WHITELIST)
    if any(_entry_name(entry).casefold() == name.casefold() for entry in entries):
        return
    entries.append({"uuid": _uuid_for(server, name), "name": name})
    _write_json(server, WHITELIST, entries)


def remove_whitelist(server: Any, name: str) -> None:
    """Remove a player from whitelist.json, keeping the other entries untouched."""
    name = validate_name(name)
    entries = _json_list(server, WHITELIST)
    kept = [entry for entry in entries
            if _entry_name(entry).casefold() != name.casefold()]
    if len(kept) != len(entries):
        _write_json(server, WHITELIST, kept)


def grant_op(server: Any, name: str) -> None:
    """Add (or keep) a player in ops.json with the vanilla operator defaults."""
    name = validate_name(name)
    entries = _json_list(server, OPS)
    if any(_entry_name(entry).casefold() == name.casefold() for entry in entries):
        return
    entries.append({"uuid": _uuid_for(server, name), "name": name, "level": 4,
                    "bypassesPlayerLimit": False})
    _write_json(server, OPS, entries)


def revoke_op(server: Any, name: str) -> None:
    """Remove a player from ops.json."""
    name = validate_name(name)
    entries = _json_list(server, OPS)
    kept = [entry for entry in entries
            if _entry_name(entry).casefold() != name.casefold()]
    if len(kept) != len(entries):
        _write_json(server, OPS, kept)


def ban_player(server: Any, name: str, reason: str = "") -> None:
    """Add a player to banned-players.json."""
    name = validate_name(name)
    entries = _json_list(server, BANNED_PLAYERS)
    if any(_entry_name(entry).casefold() == name.casefold() for entry in entries):
        return
    entries.append({"uuid": _uuid_for(server, name), "name": name, "reason": reason})
    _write_json(server, BANNED_PLAYERS, entries)


def unban_player(server: Any, name: str) -> None:
    """Remove a player from banned-players.json (modern and legacy entries)."""
    name = validate_name(name)
    entries = _json_list(server, BANNED_PLAYERS)
    kept = [entry for entry in entries
            if _entry_name(entry).casefold() != name.casefold()]
    if len(kept) != len(entries):
        _write_json(server, BANNED_PLAYERS, kept)


def ban_ip(server: Any, address: str, reason: str = "") -> None:
    """Add an IP address or CIDR network to banned-ips.json."""
    address = validate_address(address)
    entries = _json_list(server, BANNED_IPS)
    if any(_entry_ip(entry).casefold() == address.casefold() for entry in entries):
        return
    entries.append({"ip": address, "reason": reason})
    _write_json(server, BANNED_IPS, entries)


def unban_ip(server: Any, address: str) -> None:
    """Remove an IP address or CIDR network from banned-ips.json."""
    address = validate_address(address)
    entries = _json_list(server, BANNED_IPS)
    kept = [entry for entry in entries
            if _entry_ip(entry).casefold() != address.casefold()]
    if len(kept) != len(entries):
        _write_json(server, BANNED_IPS, kept)


# ------------------------------------------------------------ running server


def is_active(server: Any) -> bool:
    """True when the server process is alive (or starting)."""
    if bool(getattr(server, "is_active", False)):
        return True
    state = getattr(server, "state", None)
    return str(getattr(state, "value", state)).lower() in ("starting", "running")


def _command(action: str, value: str, reason: str) -> str:
    reason_part = f" {reason.strip()}" if reason and reason.strip() else ""
    return PLAYER_ACTIONS[action].format(value=value, reason=reason_part).strip()


def _apply_stopped(server: Any, action: str, value: str, reason: str) -> None:
    helpers = {
        "add_whitelist": add_whitelist,
        "remove_whitelist": remove_whitelist,
        "grant_op": grant_op,
        "revoke_op": revoke_op,
        "ban_player": ban_player,
        "unban_player": unban_player,
        "ban_ip": ban_ip,
        "unban_ip": unban_ip,
    }
    helpers[action](server, value, reason) if action in ("ban_player", "ban_ip") \
        else helpers[action](server, value)


async def run_player_action(server: Any, action: str, value: str,
                            reason: str = "") -> None:
    """Apply a player action: console command while running, JSON files if stopped.

    Never writes the vanilla files of an active server: Minecraft owns them.
    ``ban-ip`` also accepts a player name while the server is running, because
    the vanilla command resolves it to the player's current address.
    """
    if action not in PLAYER_ACTIONS:
        raise ValueError(_("Unknown player action: {action}", action=action))
    value = (value or "").strip()
    if action in ("ban_ip", "unban_ip"):
        value = _validate_target(value, allow_name=True)
    else:
        value = validate_name(value)
    command = _command(action, value, reason)

    if is_active(server):
        await server_manager.send_command(server, command)
        return

    if action in ("ban_ip", "unban_ip"):
        # Names can't be resolved without the server: the IP must be explicit.
        validate_address(value)
    _apply_stopped(server, action, value, reason)
