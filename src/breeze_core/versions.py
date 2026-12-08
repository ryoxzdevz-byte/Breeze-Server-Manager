"""Catalog of downloadable server versions.

The upstream breeze_core catalog only knew Vanilla, Paper, Forge and Fabric. This
vendored copy keeps the same ``{version: url}`` JSON shape for those four and
adds the forks requested by CraftIP. Some forks expose a real API (Leaves,
NeoForge, Magma); for the others the catalog uses the maintained jar lists or
builds a direct download URL.
"""

from __future__ import annotations

import logging
import re
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping

import requests

from breeze_core.config import ServerType
from breeze_core.exceptions import DownloadError, VersionNotFoundError

logger = logging.getLogger(__name__)

_JARS_BASE = (
    "https://raw.githubusercontent.com/ddavidel/minecraft-server-jars/"
    "refs/heads/main/versions/"
)

DEFAULT_SOURCES: dict[ServerType, str] = {
    ServerType.VANILLA: f"{_JARS_BASE}vanilla_version_list.json",
    ServerType.PAPER: f"{_JARS_BASE}paper_version_list.json",
    ServerType.FORGE: "https://raw.githubusercontent.com/ddavidel/minecraft-forge-links/refs/heads/main/version_list.json",
    ServerType.FABRIC: f"{_JARS_BASE}fabric_version_list.json",
    ServerType.CRAFTBUKKIT: f"{_JARS_BASE}craftbukkit_version_list.json",
    ServerType.FOLIA: f"{_JARS_BASE}folia_version_list.json",
    ServerType.PUFFERFISH: f"{_JARS_BASE}pufferfish_version_list.json",
    ServerType.PURPUR: f"{_JARS_BASE}purpur_version_list.json",
    ServerType.LEAVES: "https://api.leavesmc.org/v2/projects/leaves",
    ServerType.SPIGOT: "https://launchermeta.mojang.com/mc/game/version_manifest.json",
    ServerType.NEOFORGE: "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge",
    ServerType.QUILT: "https://meta.quiltmc.org/v3/versions/game",
    ServerType.MOHIST: "https://repo1.maven.org/maven2/com/mohistmc/mohist/maven-metadata.xml",
    ServerType.MAGMA: "https://magmafoundation.org/api/versions?limit=0",
}

# Forge installs older than this use a layout breeze_core cannot run.
MIN_FORGE_MC_VERSION = (1, 17)

_STABLE_RE = re.compile(r"^\d+(\.\d+)*(-\d+(\.\d+)*)?$")

# QuiltServer runs the official installer, so the catalog maps Minecraft
# versions to the installer jar rather than to a ready-made server jar.
QUILT_INSTALLER_URL = (
    "https://maven.quiltmc.org/repository/release/org/quiltmc/quilt-installer/"
    "0.15.1/quilt-installer-0.15.1.jar"
)

Fetcher = Callable[[float], dict[str, str]]


def minecraft_version(version: str) -> str:
    """Minecraft part of a version id (``"1.20.6-50.1.39"`` -> ``"1.20.6"``)."""
    return version.split("-", 1)[0]


def version_key(version: str) -> tuple[int, ...]:
    """Sort key for dotted versions. Non-numeric parts sort as 0."""
    parts = re.split(r"[.\-]", version)
    return tuple(int(p) if p.isdigit() else 0 for p in parts)


def is_stable(version: str) -> bool:
    """True for release versions (no snapshot/pre/rc suffix)."""
    return bool(_STABLE_RE.match(version))


def _get_json(url: str, timeout: float):
    """GET ``url`` and decode JSON, translating network errors for the UI."""
    try:
        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as e:
        raise DownloadError(f"Can't load versions from {url}: {e}") from e


def _fetch_mcutils(platform: str) -> Fetcher:
    """Build a fetcher from the mcutils server-jar index (Purpur, Quilt, ...)."""
    def fetch(timeout: float) -> dict[str, str]:
        payload = _get_json(f"https://mcutils.com/api/server-jars/{platform}", timeout)
        if not isinstance(payload, list):
            raise DownloadError(f"Invalid mcutils response for {platform}")
        result: dict[str, str] = {}
        for entry in payload:
            version = str(entry.get("version", ""))
            url = entry.get("downloadUrl") or entry.get("url")
            if version and url:
                result[version] = url
        return result
    return fetch


def _fetch_leaves(timeout: float) -> dict[str, str]:
    payload = _get_json("https://api.leavesmc.org/v2/projects/leaves", timeout)
    versions = payload.get("versions", []) if isinstance(payload, dict) else []
    result: dict[str, str] = {}
    for version in versions:
        build = _get_json(
            f"https://api.leavesmc.org/v2/projects/leaves/versions/{version}/builds/latest",
            timeout,
        )
        number = build.get("build") if isinstance(build, dict) else None
        if number is not None:
            result[str(version)] = (
                "https://api.leavesmc.org/v2/projects/leaves/versions/"
                f"{version}/builds/{number}/downloads/application"
            )
    return result


def _fetch_quilt(timeout: float) -> dict[str, str]:
    """Map Minecraft versions to the official Quilt installer jar."""
    payload = _get_json(DEFAULT_SOURCES[ServerType.QUILT], timeout)
    versions = payload if isinstance(payload, list) else []
    result: dict[str, str] = {}
    for entry in versions:
        if not isinstance(entry, dict):
            continue
        if entry.get("stable") is False:
            continue
        version = str(entry.get("version", ""))
        if version:
            result[version] = QUILT_INSTALLER_URL
    return result


def _fetch_spigot(timeout: float) -> dict[str, str]:
    """Spigot has no public jar API: use Mojang releases + getbukkit's jars."""
    payload = _get_json(
        "https://launchermeta.mojang.com/mc/game/version_manifest.json", timeout
    )
    result: dict[str, str] = {}
    for entry in payload.get("versions", []):
        version = str(entry.get("id", ""))
        if entry.get("type") != "release" or version_key(version) < (1, 8):
            continue
        result[version] = f"https://download.getbukkit.org/spigot/spigot-{version}.jar"
    return result


def _fetch_neo_forge(timeout: float) -> dict[str, str]:
    payload = _get_json(
        "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge",
        timeout,
    )
    result: dict[str, str] = {}
    for value in payload.get("versions", []) if isinstance(payload, dict) else []:
        version = str(value)
        result[version] = (
            "https://maven.neoforged.net/releases/net/neoforged/neoforge/"
            f"{version}/neoforge-{version}-installer.jar"
        )
    return result


def _fetch_mohist(timeout: float) -> dict[str, str]:
    try:
        response = requests.get(DEFAULT_SOURCES[ServerType.MOHIST], timeout=timeout)
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except (requests.RequestException, ET.ParseError) as e:
        raise DownloadError(f"Can't load Mohist versions: {e}") from e
    result: dict[str, str] = {}
    for node in root.findall(".//version"):
        version = (node.text or "").strip()
        if version:
            result[version] = (
                "https://repo1.maven.org/maven2/com/mohistmc/mohist/"
                f"{version}/mohist-{version}-launcher.jar"
            )
    return result


def _fetch_magma(timeout: float) -> dict[str, str]:
    payload = _get_json(DEFAULT_SOURCES[ServerType.MAGMA], timeout)
    result: dict[str, str] = {}
    for entry in payload.get("versions", []) if isinstance(payload, dict) else []:
        if not isinstance(entry, dict):
            continue
        version = str(entry.get("version", ""))
        url = entry.get("installerUrl") or entry.get("launcherUrl")
        if version and url:
            result[version] = url
    return result


# Dynamic sources. They are kept separate from the static JSON lists so a
# caller can still pass a pre-built ``data`` mapping and stay offline.
DEFAULT_FETCHERS: dict[ServerType, Fetcher] = {
    ServerType.LEAVES: _fetch_leaves,
    ServerType.SPIGOT: _fetch_spigot,
    ServerType.NEOFORGE: _fetch_neo_forge,
    ServerType.QUILT: _fetch_quilt,
    ServerType.MOHIST: _fetch_mohist,
    ServerType.MAGMA: _fetch_magma,
}


class VersionCatalog:
    """Map ``(server type, version)`` to a download URL.

    Data is fetched lazily. Pass ``data`` to use a pre-built catalog (no network
    access) or ``fetchers`` to override one of the dynamic sources.
    """

    def __init__(
        self,
        sources: Mapping[ServerType, str] | None = None,
        data: Mapping[ServerType, Mapping[str, str]] | None = None,
        timeout: float = 10,
        fetchers: Mapping[ServerType, Fetcher] | None = None,
    ) -> None:
        self.sources = dict(sources or DEFAULT_SOURCES)
        self.fetchers = dict(DEFAULT_FETCHERS)
        if fetchers:
            self.fetchers.update(fetchers)
        self.timeout = timeout
        self._data: dict[ServerType, dict[str, str]] = {}
        self._lock = threading.Lock()
        for server_type, versions in (data or {}).items():
            self._data[ServerType(server_type)] = self._filter(ServerType(server_type), versions)

    @staticmethod
    def _filter(server_type: ServerType, versions: Mapping[str, str]) -> dict[str, str]:
        if server_type in (ServerType.FORGE, ServerType.NEOFORGE):
            return {
                v: url
                for v, url in versions.items()
                if version_key(minecraft_version(v))[:2] >= MIN_FORGE_MC_VERSION
            }
        return dict(versions)

    def _fetch(self, server_type: ServerType) -> dict[str, str]:
        fetcher = self.fetchers.get(server_type)
        if fetcher is not None:
            payload = fetcher(self.timeout)
            logger.info("Loaded %d %s versions", len(payload), server_type.label)
            return self._filter(server_type, payload)

        url = self.sources[server_type]
        payload = _get_json(url, self.timeout)
        logger.info("Loaded %d %s versions", len(payload), server_type.label)
        return self._filter(server_type, payload)

    def _get(self, server_type: ServerType) -> dict[str, str]:
        server_type = ServerType(server_type)
        with self._lock:
            if server_type not in self._data:
                self._data[server_type] = self._fetch(server_type)
            return self._data[server_type]

    def load(self, *server_types: ServerType) -> None:
        """Eagerly fetch the given types (all known sources if none given)."""
        for server_type in server_types or tuple(self.sources):
            self._get(server_type)

    def refresh(self) -> None:
        """Drop cached data and fetch it again."""
        with self._lock:
            loaded = list(self._data)
            self._data.clear()
        self.load(*loaded)

    def versions(self, server_type: ServerType, *, stable_only: bool = True) -> list[str]:
        """Available versions, newest first.

        Some forks (notably Magma) publish only builds with a qualifier such as
        ``-beta``. If a fork has no release matching :func:`is_stable`, show its
        available builds instead of leaving the version list empty.
        """
        versions = self._get(server_type)
        result = [v for v in versions if not stable_only or is_stable(v)] or list(versions)
        return sorted(result, key=version_key, reverse=True)

    def latest(self, server_type: ServerType, *, stable_only: bool = True) -> str | None:
        """Newest available version, or ``None`` if there are none."""
        versions = self.versions(server_type, stable_only=stable_only)
        return versions[0] if versions else None

    def download_url(self, server_type: ServerType, version: str) -> str:
        """URL of the server jar/installer for ``version``."""
        url = self._get(server_type).get(version)
        if not url:
            raise VersionNotFoundError(
                f"{ServerType(server_type).label} version {version!r} not found"
            )
        return url
