"""Exceptions raised by breeze_core.

Messages are plain English; applications that need localized messages
should catch these types and translate them.
"""


class BreezeError(Exception):
    """Base class for every error raised by breeze_core."""


class ServerNotFoundError(BreezeError, KeyError):
    """No server with the requested id is registered."""


class ServerStateError(BreezeError):
    """The operation is not allowed in the server's current state."""


class ServerRunningError(ServerStateError):
    """The operation requires the server to be stopped."""


class ServerNotRunningError(ServerStateError):
    """The operation requires the server to be running."""


class EulaNotAcceptedError(ServerStateError):
    """The server cannot start until the Minecraft EULA is accepted."""


class JavaNotFoundError(BreezeError, FileNotFoundError):
    """The configured Java executable could not be found."""


class VersionNotFoundError(BreezeError, LookupError):
    """The requested Minecraft version is not available for the server type."""


class UnsupportedVersionError(BreezeError):
    """The version is known, but breeze_core cannot install or run it."""


class DownloadError(BreezeError):
    """A file could not be downloaded."""


class InstallError(BreezeError):
    """Server installation failed."""


class ServerBusyError(ServerStateError):
    """Another operation (backup, restore, export, delete) is running on the server."""


class BackupError(BreezeError):
    """A backup, restore, export or import failed."""


class InsufficientDiskSpaceError(BackupError, OSError):
    """There is not enough free disk space for the operation."""


class InvalidArchiveError(BackupError):
    """The archive is not a valid breeze_core backup/export (corrupted, no manifest, unsafe entries)."""


class UnsupportedArchiveVersionError(InvalidArchiveError):
    """The archive was created by a newer version of breeze_core."""


class IncompatibleBackupError(BackupError):
    """The backup belongs to a different server type than the server it is restored into."""


class InvalidServerFolderError(BreezeError):
    """The folder doesn't look like a Minecraft server that can be imported."""
