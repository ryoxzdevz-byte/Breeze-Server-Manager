"""Editable server config files shown in the detail pages."""

from __future__ import annotations

from breeze_core import MinecraftServer

from breeze.core.server_manager import config_file_exists
from breeze.core.translations import translate as _

# Labels of the editor buttons for well known config files
CONFIG_FILE_LABELS = {
    "server.properties": "Edit server properties",
    "spigot.yml": "Edit spigot properties",
    "paper.yml": "Edit paper properties",
    "config/paper-global.yml": "Edit paper properties",
    "bukkit.yml": "Edit bukkit properties",
    "config/paper-world-defaults.yml": "Edit paper world defaults",
    "purpur.yml": "Edit purpur properties",
    "config/purpur-global.yml": "Edit purpur properties",
    "config/purpur-world-defaults.yml": "Edit purpur world defaults",
    "pufferfish.yml": "Edit pufferfish properties",
    "leaves.yml": "Edit leaves properties",
    "config/folia-global.yml": "Edit folia properties",
    "config/folia-world-defaults.yml": "Edit folia world defaults",
    "config/fml.toml": "Edit Forge loader settings",
    "config/forge-common.toml": "Edit Forge settings",
    "config/neoforge-common.toml": "Edit NeoForge settings",
    "config/magma.toml": "Edit Magma settings",
    "config/fabric.properties": "Edit Fabric loader settings",
    "quilt.yml": "Edit Quilt settings",
}


# Names of the well known config files (configuration page)
CONFIG_FILE_TITLES = {
    "server.properties": "Server properties",
    "spigot.yml": "Spigot",
    "paper.yml": "Paper",
    "config/paper-global.yml": "Paper global",
    "bukkit.yml": "Bukkit",
    "config/paper-world-defaults.yml": "Paper world defaults",
    "purpur.yml": "Purpur",
    "config/purpur-global.yml": "Purpur global",
    "config/purpur-world-defaults.yml": "Purpur world defaults",
    "pufferfish.yml": "Pufferfish",
    "leaves.yml": "Leaves",
    "config/folia-global.yml": "Folia global",
    "config/folia-world-defaults.yml": "Folia world defaults",
    "config/fml.toml": "Forge loader",
    "config/forge-common.toml": "Forge",
    "config/neoforge-common.toml": "NeoForge",
    "config/magma.toml": "Magma",
    "config/fabric.properties": "Fabric loader",
    "quilt.yml": "Quilt",
}


def _pretty_name(filename: str) -> str:
    """Human-readable fallback for config files we don't know by name."""
    stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    words = stem.replace("-", " ").replace("_", " ").split()
    return " ".join(word[:1].upper() + word[1:] for word in words) or filename


def config_file_title(filename: str) -> str:
    return _(CONFIG_FILE_TITLES.get(filename, _pretty_name(filename)))


def config_file_label(filename: str) -> str:
    return _(CONFIG_FILE_LABELS.get(filename, "Edit {file}"), file=filename)


def visible_config_files(server: MinecraftServer, *,
                         include_missing: bool = False) -> list[tuple[str, bool]]:
    """``(filename, exists)`` for the config file buttons.

    ``server.properties`` is generated on the first start. The dashboard shows
    only files that already exist; the Configuration page uses
    ``include_missing=True`` so the fork-specific files are visible (disabled)
    before the first launch too.
    """
    files: list[tuple[str, bool]] = []
    for filename in server.CONFIG_FILES:
        exists = config_file_exists(server, filename)
        if filename != "server.properties" and not exists and not include_missing:
            continue
        files.append((filename, exists))
    return files
