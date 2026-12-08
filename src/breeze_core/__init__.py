"""breeze_core - create, run and manage Minecraft servers.

Quick start::

    import asyncio
    from breeze_core import ServerManager, ServerType

    manager = ServerManager("servers")
    manager.load()
    server = manager.create("My server", "1.21.4", ServerType.PAPER, accept_eula=True)

    async def main():
        server.add_output_listener(lambda srv, line: print(line))
        await server.start()
        ...
        await server.stop()

    asyncio.run(main())
"""

import logging

from breeze_core.backup import (
    DEFAULT_EXCLUDE,
    FORMAT_VERSION,
    Backup,
    BackupKind,
    BackupManifest,
    create_archive,
    extract_archive,
    read_manifest,
)
from breeze_core.config import ServerConfig, ServerState, ServerType
from breeze_core.exceptions import (
    BackupError,
    DownloadError,
    EulaNotAcceptedError,
    IncompatibleBackupError,
    InstallError,
    InsufficientDiskSpaceError,
    InvalidArchiveError,
    InvalidServerFolderError,
    JavaNotFoundError,
    BreezeError,
    ServerBusyError,
    ServerNotFoundError,
    ServerNotRunningError,
    ServerRunningError,
    ServerStateError,
    UnsupportedArchiveVersionError,
    UnsupportedVersionError,
    VersionNotFoundError,
)
from breeze_core.folders import DetectedServer, detect_server_folder
from breeze_core.manager import ArchiveInfo, ServerManager
from breeze_core.monitor import ProcessMonitor, ResourceUsage
from breeze_core.servers import (
    CraftBukkitServer,
    FabricServer,
    FoliaServer,
    ForgeServer,
    InstallerArgsServer,
    LeavesServer,
    MagmaServer,
    MinecraftServer,
    MohistServer,
    NeoForgeServer,
    PaperServer,
    PurpurServer,
    PufferfishServer,
    QuiltServer,
    SpigotServer,
    VanillaServer,
    server_from_config,
)
from breeze_core.system import suggested_ram_gb, total_ram_gb
from breeze_core.versions import VersionCatalog

logging.getLogger(__name__).addHandler(logging.NullHandler())

__version__ = "0.3.1"

__all__ = [
    "DEFAULT_EXCLUDE",
    "FORMAT_VERSION",
    "ArchiveInfo",
    "Backup",
    "BackupError",
    "BackupKind",
    "BackupManifest",
    "CraftBukkitServer",
    "DetectedServer",
    "DownloadError",
    "EulaNotAcceptedError",
    "FabricServer",
    "FoliaServer",
    "ForgeServer",
    "IncompatibleBackupError",
    "InstallError",
    "InstallerArgsServer",
    "InsufficientDiskSpaceError",
    "InvalidArchiveError",
    "InvalidServerFolderError",
    "JavaNotFoundError",
    "LeavesServer",
    "BreezeError",
    "MagmaServer",
    "MinecraftServer",
    "MohistServer",
    "NeoForgeServer",
    "PaperServer",
    "ProcessMonitor",
    "PurpurServer",
    "PufferfishServer",
    "QuiltServer",
    "SpigotServer",
    "ResourceUsage",
    "ServerBusyError",
    "ServerConfig",
    "ServerManager",
    "ServerNotFoundError",
    "ServerNotRunningError",
    "ServerRunningError",
    "ServerState",
    "ServerStateError",
    "ServerType",
    "UnsupportedArchiveVersionError",
    "UnsupportedVersionError",
    "VanillaServer",
    "VersionCatalog",
    "VersionNotFoundError",
    "create_archive",
    "detect_server_folder",
    "extract_archive",
    "read_manifest",
    "server_from_config",
    "suggested_ram_gb",
    "total_ram_gb",
]
