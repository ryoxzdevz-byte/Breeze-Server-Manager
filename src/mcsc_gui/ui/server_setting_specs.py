"""Grouped ``server.properties`` settings shown on the server Settings page.

The keys here are a safe, Play-Hosting-style subset of the vanilla properties
file. Breeze-managed keys (``enable-query`` / ``query.port``) are deliberately
absent: they are rewritten at every start while player tracking is on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Source strings: translate() is applied when the page is built, so a language
# change at runtime is picked up without reloading this module.
BOOL = "bool"
INT = "int"
TEXT = "text"
CHOICE = "choice"


@dataclass(frozen=True)
class SettingSpec:
    """One editable ``server.properties`` key and its vanilla default."""

    key: str
    label: str
    kind: str
    default: Any
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None

    def parse(self, raw: Any) -> Any:
        """Value of the right type for the control (fallback: vanilla default)."""
        if self.kind == BOOL:
            text = str(raw).strip().lower()
            if text in ("true", "1", "yes", "on"):
                return True
            if text in ("false", "0", "no", "off"):
                return False
            return bool(self.default)
        if self.kind == INT:
            try:
                value = int(str(raw).strip())
            except (TypeError, ValueError):
                value = int(self.default)
            if self.minimum is not None:
                value = max(self.minimum, value)
            if self.maximum is not None:
                value = min(self.maximum, value)
            return value
        if self.kind == CHOICE:
            text = str(raw).strip()
            return text or str(self.default)
        return str(raw) if raw is not None else ""

    def as_property(self, value: Any) -> str:
        """Write back the exact string format used in ``server.properties``."""
        if self.kind == BOOL:
            return "true" if value else "false"
        if self.kind == INT:
            return str(int(value))
        return str(value)


@dataclass(frozen=True)
class SettingGroup:
    """A card of related properties."""

    title: str
    specs: tuple[SettingSpec, ...]


GROUPS: tuple[SettingGroup, ...] = (
    # Deliberately tiny: every other server.properties key stays in the
    # Configuration editor, where fork-specific files are edited too.
    SettingGroup("SERVER SETTINGS", (
        SettingSpec("max-players", "Max players", INT, 20, minimum=1, maximum=1000),
        SettingSpec("difficulty", "Difficulty", CHOICE, "easy",
                    choices=("peaceful", "easy", "normal", "hard")),
        SettingSpec("gamemode", "Game mode", CHOICE, "survival",
                    choices=("survival", "creative", "adventure", "spectator")),
        SettingSpec("enable-command-block", "Enable command block", BOOL, False),
        SettingSpec("hardcore", "Hardcore", BOOL, False),
        SettingSpec("motd", "MOTD", TEXT, "A Minecraft Server"),
    )),
)


def default_values() -> dict[str, Any]:
    """Typed vanilla defaults, keyed by property name."""
    return {spec.key: spec.default for group in GROUPS for spec in group.specs}
