"""Forge-style installers that generate argument files (NeoForge, Magma)."""

from __future__ import annotations

import os
from pathlib import Path

from breeze_core.config import ServerType
from breeze_core.exceptions import UnsupportedVersionError
from breeze_core.servers.forge import ForgeServer
from breeze_core.servers.paper import PaperServer
from breeze_core.versions import version_key


class InstallerArgsServer(ForgeServer):
    """Forge installer layout with a configurable library group.

    NeoForge and Magma installers generate the same ``win_args.txt`` /
    ``unix_args.txt`` files as Forge, but under a different Maven group.
    """

    LIBRARY_BASE = "libraries/net/minecraftforge/forge"
    FALLBACK_LIBRARY_BASE = "libraries/net/minecraftforge/forge"

    def _args_file(self) -> Path:
        name = "win_args.txt" if os.name == "nt" else "unix_args.txt"
        bases = [self.LIBRARY_BASE]
        if self.FALLBACK_LIBRARY_BASE not in bases:
            bases.append(self.FALLBACK_LIBRARY_BASE)
        candidates: list[Path] = []
        for base in bases:
            candidates.extend(
                (self.server_dir / base).glob(f"*/{name}")
            )
        candidates = sorted(candidates, key=lambda p: version_key(p.parent.name), reverse=True)
        if not candidates:
            raise UnsupportedVersionError(
                f"{type(self).__name__} {self.version} has no {name}; "
                "only versions with generated argument files are supported"
            )
        for candidate in candidates:
            if candidate.parent.name == self.version:
                return candidate.relative_to(self.server_dir)
        return candidates[0].relative_to(self.server_dir)


class NeoForgeServer(InstallerArgsServer):
    """Minecraft NeoForge, installed from its official installer jar."""

    server_type = ServerType.NEOFORGE
    LIBRARY_BASE = "libraries/net/neoforged/neoforge"
    FALLBACK_LIBRARY_BASE = "libraries/net/minecraftforge/forge"
    CONFIG_FILES = (
        "server.properties",
        "config/fml.toml",
        "config/neoforge-common.toml",
    )
    INSTALL_DIR = "server"


class MagmaServer(InstallerArgsServer):
    """Magma (Forge + Bukkit), installed from its official installer jar."""

    server_type = ServerType.MAGMA
    LIBRARY_BASE = "libraries/org/magmafoundation/magma"
    FALLBACK_LIBRARY_BASE = "libraries/net/minecraftforge/forge"
    INSTALL_DIR = "server"
    CONFIG_FILES = InstallerArgsServer.CONFIG_FILES + (
        "bukkit.yml",
        "spigot.yml",
        "config/magma.toml",
    )


class MohistServer(PaperServer):
    """Mohist (Forge + Bukkit), installed from its self-contained launcher jar."""

    server_type = ServerType.MOHIST
    CONFIG_FILES = PaperServer.CONFIG_FILES + ("config/forge.toml",)

    @property
    def mods_dir(self) -> Path:
        return self.server_dir / "mods"
