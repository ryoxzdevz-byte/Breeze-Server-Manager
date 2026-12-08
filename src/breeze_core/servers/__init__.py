"""Server types."""

from breeze_core.config import ServerConfig, ServerType
from breeze_core.servers.base import MinecraftServer, OutputListener, StateListener
from breeze_core.servers.fabric import FabricServer
from breeze_core.servers.forks import (
    CraftBukkitServer,
    FoliaServer,
    LeavesServer,
    PurpurServer,
    PufferfishServer,
    SpigotServer,
)
from breeze_core.servers.forge import ForgeServer
from breeze_core.servers.modded_installer import (
    InstallerArgsServer,
    MagmaServer,
    MohistServer,
    NeoForgeServer,
)
from breeze_core.servers.paper import PaperServer
from breeze_core.servers.quilt import QuiltServer
from breeze_core.servers.vanilla import VanillaServer

SERVER_CLASSES: dict[ServerType, type[MinecraftServer]] = {
    ServerType.VANILLA: VanillaServer,
    ServerType.PAPER: PaperServer,
    ServerType.FORGE: ForgeServer,
    ServerType.FABRIC: FabricServer,
    # Bukkit-derived forks: same layout as Paper, but each one can add its own
    # config files (purpur.yml, folia-global.yml, ...) to the Configuration page.
    ServerType.PURPUR: PurpurServer,
    ServerType.PUFFERFISH: PufferfishServer,
    ServerType.LEAVES: LeavesServer,
    ServerType.FOLIA: FoliaServer,
    ServerType.SPIGOT: SpigotServer,
    ServerType.CRAFTBUKKIT: CraftBukkitServer,
    ServerType.MOHIST: MohistServer,
    # Modded installers need their own layout.
    ServerType.NEOFORGE: NeoForgeServer,
    ServerType.MAGMA: MagmaServer,
    ServerType.QUILT: QuiltServer,
}


def server_from_config(config: ServerConfig, **kwargs) -> MinecraftServer:
    """Instantiate the right :class:`MinecraftServer` subclass for ``config``."""
    try:
        server_class = SERVER_CLASSES[config.server_type]
    except KeyError:
        server_class = VanillaServer
    return server_class(config, **kwargs)


__all__ = [
    "SERVER_CLASSES",
    "CraftBukkitServer",
    "FabricServer",
    "FoliaServer",
    "ForgeServer",
    "InstallerArgsServer",
    "LeavesServer",
    "MagmaServer",
    "MinecraftServer",
    "MohistServer",
    "NeoForgeServer",
    "OutputListener",
    "PaperServer",
    "PurpurServer",
    "PufferfishServer",
    "QuiltServer",
    "SpigotServer",
    "StateListener",
    "VanillaServer",
    "server_from_config",
]
