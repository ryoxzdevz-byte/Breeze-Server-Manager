"""Quilt server, installed with the official Quilt installer."""

from __future__ import annotations

import logging
import subprocess

import requests

from breeze_core.config import ServerType
from breeze_core.download import download_file
from breeze_core.exceptions import InstallError, JavaNotFoundError
from breeze_core.servers.base import MinecraftServer
from breeze_core.system import NO_WINDOW_FLAGS

logger = logging.getLogger(__name__)

_META_URL = "https://meta.quiltmc.org/v3/versions/loader"


def latest_loader(timeout: float = 10) -> str:
    """Newest stable Quilt Loader version from the official meta API."""
    try:
        response = requests.get(_META_URL, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as e:
        raise InstallError(f"Can't load Quilt loader versions: {e}") from e
    for entry in payload if isinstance(payload, list) else []:
        version = str(entry.get("version", ""))
        if version and "-" not in version:
            return version
    raise InstallError("No stable Quilt loader version found")


class QuiltServer(MinecraftServer):
    """Quilt for Minecraft servers, using the official installer.

    The catalog version is the Minecraft version; the loader version is read
    from Quilt's meta API at install time.
    """

    server_type = ServerType.QUILT
    INSTALLER_NAME = "quilt-installer.jar"
    CONFIG_FILES = ("server.properties", "quilt.yml")
    INSTALL_DIR = "server"

    @property
    def mods_dir(self):
        return self.server_dir / "mods"

    def install(self, download_url: str, *, accept_eula: bool = False) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        download_file(download_url, self.path / self.INSTALLER_NAME)
        loader = latest_loader()
        command = [
            self.config.java_path,
            "-jar",
            self.INSTALLER_NAME,
            "install",
            "server",
            self.version,
            loader,
            "--install-dir=server",
            "--download-server",
        ]
        try:
            result = subprocess.run(
                command,
                cwd=self.path,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
                creationflags=NO_WINDOW_FLAGS,
            )
        except FileNotFoundError as e:
            raise JavaNotFoundError(f"Java executable not found: {self.config.java_path!r}") from e
        if result.returncode != 0:
            raise InstallError(
                f"Quilt installer exited with code {result.returncode}:\n"
                + (result.stdout or "")[-2000:]
            )
        if not (self.server_dir / "server.jar").is_file():
            raise InstallError("Quilt installer didn't create server.jar")
        if accept_eula:
            self.accept_eula()

    @property
    def server_dir(self):
        return self.path / "server"

