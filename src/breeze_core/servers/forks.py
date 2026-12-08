"""Bukkit/Paper-derived forks with their own configuration files.

All these forks use the same install/layout as Paper, but expose a few extra
files in the Configuration page. Keeping the subclasses separate means the
editor only offers files that the selected fork can actually generate.
"""

from __future__ import annotations

from breeze_core.servers.paper import PaperServer


class SpigotServer(PaperServer):
    """Spigot: Bukkit config plus Spigot's own tuning file."""

    CONFIG_FILES = ("server.properties", "bukkit.yml", "spigot.yml")


class CraftBukkitServer(PaperServer):
    """CraftBukkit: Bukkit config only."""

    CONFIG_FILES = ("server.properties", "bukkit.yml")


class PurpurServer(PaperServer):
    """Purpur: Paper files plus Purpur-specific tuning."""

    CONFIG_FILES = PaperServer.CONFIG_FILES + (
        "purpur.yml",
        "config/purpur-global.yml",
        "config/purpur-world-defaults.yml",
    )


class PufferfishServer(PaperServer):
    """Pufferfish: Paper files plus its performance config."""

    CONFIG_FILES = PaperServer.CONFIG_FILES + ("pufferfish.yml",)


class LeavesServer(PaperServer):
    """Leaves: Paper files plus its own config."""

    CONFIG_FILES = PaperServer.CONFIG_FILES + ("leaves.yml",)


class FoliaServer(PaperServer):
    """Folia: regionised Paper fork, with separate global/world configs."""

    CONFIG_FILES = PaperServer.CONFIG_FILES + (
        "config/folia-global.yml",
        "config/folia-world-defaults.yml",
    )


__all__ = [
    "CraftBukkitServer",
    "FoliaServer",
    "LeavesServer",
    "PurpurServer",
    "PufferfishServer",
    "SpigotServer",
]
