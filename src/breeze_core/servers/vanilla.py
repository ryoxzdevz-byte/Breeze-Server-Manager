"""Vanilla (Mojang) server."""

from breeze_core.config import ServerType
from breeze_core.servers.base import MinecraftServer


class VanillaServer(MinecraftServer):
    """Official Mojang server jar."""

    server_type = ServerType.VANILLA
