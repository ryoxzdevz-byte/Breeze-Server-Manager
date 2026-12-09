"""Modrinth browser for server plugins and mods.

The app keeps its own UI: this module only provides the search, version and
install operations used by the Mods and Plugins pages. Downloads are verified
with the SHA-512 hash published by Modrinth before they are added to the server.

A project is returned only when it has a real file for the server's Minecraft
version *and* loader. A Purpur server will therefore never offer a plugin that
only publishes a Folia build, for example.
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import shutil
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import requests

from breeze_core import MinecraftServer, ServerType
from breeze_core.download import download_file
from breeze_core.exceptions import DownloadError
from breeze_core.versions import minecraft_version

API_BASE = "https://api.modrinth.com/v2"


def _app_version() -> str:
    try:
        return version("breeze")
    except PackageNotFoundError:
        return "dev"


USER_AGENT = f"ryoxzdevz-byte/Breeze-Server-Manager/{_app_version()} (Breeze)"

# Catalog requests share one connection pool and a short-lived in-memory cache.
# A single search asks for ~20 version lists: reusing TLS connections and
# remembering answers turns the second visit to Mods/Plugins into an instant
# paint instead of another round of network calls.
_CACHE_TTL = 300.0  # seconds
_CACHE_LIMIT = 512
_cache: dict[object, tuple[float, object]] = {}
_cache_lock = threading.Lock()
_http = requests.Session()
_http.headers.update({"User-Agent": USER_AGENT})


def _cache_key(endpoint: str, params: dict | None) -> object:
    return endpoint, tuple(sorted((str(k), str(v)) for k, v in (params or {}).items()))


def _cache_lookup(key: object) -> object | None:
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and now - hit[0] < _CACHE_TTL:
            return hit[1]
        if hit is not None:
            _cache.pop(key, None)
    return None


def _cache_store(key: object, payload: object) -> None:
    with _cache_lock:
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
        _cache[key] = (time.monotonic(), payload)


def clear_cache() -> None:
    """Forget cached catalog answers (used by tests and the Refresh action)."""
    with _cache_lock:
        _cache.clear()


# Sidecars written next to an addon. A removal leaves the jar alone until the
# server restarts; an install is downloaded and verified up front, then applied
# on the next start/stop because Windows locks jars used by a running server.
PENDING_SUFFIX = ".breeze-remove"
INSTALL_PENDING_SUFFIX = ".breeze-install"
STAGE_SUFFIX = ".breeze-stage"
META_SUFFIX = ".breeze-addon.json"
_LOCK = threading.RLock()

MODDED_TYPES = frozenset({
    ServerType.FORGE,
    ServerType.FABRIC,
    ServerType.NEOFORGE,
    ServerType.QUILT,
    ServerType.MOHIST,
    ServerType.MAGMA,
})

# Mohist and Magma run both Forge mods and Bukkit plugins.
HYBRID_TYPES = frozenset({ServerType.MOHIST, ServerType.MAGMA})

MOD_LOADERS: dict[ServerType, tuple[str, ...]] = {
    ServerType.FORGE: ("forge",),
    ServerType.FABRIC: ("fabric",),
    ServerType.NEOFORGE: ("neoforge",),
    ServerType.QUILT: ("quilt",),
    ServerType.MOHIST: ("forge",),
    ServerType.MAGMA: ("forge",),
}

# Modrinth has no loader tag for Pufferfish/Leaves: they are Paper-compatible.
PLUGIN_LOADERS: dict[ServerType, tuple[str, ...]] = {
    ServerType.PAPER: ("paper",),
    ServerType.PURPUR: ("purpur", "paper"),
    ServerType.PUFFERFISH: ("paper",),
    ServerType.LEAVES: ("paper",),
    ServerType.FOLIA: ("folia",),
    ServerType.SPIGOT: ("spigot",),
    ServerType.CRAFTBUKKIT: ("bukkit",),
    ServerType.MOHIST: ("bukkit",),
    ServerType.MAGMA: ("bukkit",),
}


@dataclass(frozen=True)
class AddonDependency:
    """A dependency declared by an installable file."""

    name: str
    project_id: str = ""
    version_id: str = ""
    required: bool = True
    source: str = ""  # "modrinth", "curseforge" or "" when only the jar knows it


@dataclass(frozen=True)
class AddonVersion:
    """One installable file from a Modrinth project."""

    id: str
    name: str
    version_number: str
    game_version: str
    loader: str
    file_name: str
    download_url: str
    sha512: str | None = None
    kind: str = ""
    project_id: str = ""
    project_title: str = ""
    source: str = "modrinth"  # "modrinth" or "curseforge"
    sha1: str | None = None  # CurseForge publishes SHA-1, not SHA-512
    dependencies: tuple[AddonDependency, ...] = ()


@dataclass(frozen=True)
class AddonResult:
    """One project returned by a Modrinth search."""

    id: str
    title: str
    description: str
    downloads: int = 0
    project_type: str = ""
    icon_url: str | None = None
    kind: str = ""
    compatible_versions: tuple[AddonVersion, ...] = ()
    image_url: str | None = None  # featured gallery image, preferred over icon_url
    slug: str = ""
    source: str = "modrinth"  # catalog this result came from


@dataclass(frozen=True)
class InstalledAddon:
    """A plugin/mod file already present in the server folder."""

    file_name: str
    size: int
    path: Path
    project_id: str = ""
    project_title: str = ""
    version_id: str = ""
    version_number: str = ""
    source: str = "modrinth"  # catalog this jar was installed from


@dataclass(frozen=True)
class InstallOutcome:
    """Result of :func:`install_addon`: the final path and whether it is queued."""

    path: Path
    deferred: bool = False


def _server_type(server_type: int | ServerType | str) -> ServerType:
    if isinstance(server_type, ServerType):
        return server_type
    if isinstance(server_type, int):
        return ServerType(server_type)
    return ServerType[server_type.upper()]


def supports_mods(server_type: int | ServerType | str) -> bool:
    """True for modded servers (mods/), false for plugin servers (plugins/)."""
    return _server_type(server_type) in MODDED_TYPES


def project_kind(server_type: int | ServerType | str) -> str:
    """Default Modrinth project type to search for a server fork."""
    return "mod" if supports_mods(server_type) else "plugin"


def available_kinds(server_type: int | ServerType | str) -> tuple[str, ...]:
    """Kinds this fork can actually load, in display order."""
    kind = _server_type(server_type)
    if kind in HYBRID_TYPES:
        return ("plugin", "mod")
    if kind == ServerType.VANILLA:
        return ()  # a vanilla server can't load plugins or mods
    return (project_kind(kind),)


def loaders_for(server_type: int | ServerType | str, kind: str | None = None) -> tuple[str, ...]:
    """Modrinth loader ids compatible with ``server_type`` for ``kind``."""
    kind = kind or project_kind(server_type)
    table = MOD_LOADERS if kind == "mod" else PLUGIN_LOADERS
    return table.get(_server_type(server_type), ())


def loader_for(server_type: int | ServerType | str, kind: str | None = None) -> str:
    """Primary Modrinth loader id (kept for callers that expect one string)."""
    loaders = loaders_for(server_type, kind)
    return loaders[0] if loaders else ""


def addon_dir(server_type: int | ServerType | str, server_dir: Path,
              kind: str | None = None) -> Path:
    """Folder where ``server_type`` loads plugins or mods."""
    kind = kind or project_kind(server_type)
    return Path(server_dir) / ("mods" if kind == "mod" else "plugins")


def describe_kind(server_type: int | ServerType | str) -> str:
    """Short label for the fork and the kind it loads."""
    return f"{_server_type(server_type).label} · {project_kind(server_type)}"


def _get_json(endpoint: str, params: dict | None = None, *, timeout: float) -> object:
    key = _cache_key(endpoint, params)
    cached = _cache_lookup(key)
    if cached is not None:
        return cached
    headers = {"User-Agent": USER_AGENT}
    try:
        response = _http.get(
            f"{API_BASE}/{endpoint.lstrip('/')}", params=params, headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as e:
        raise DownloadError(f"Can't load data from Modrinth: {e}") from e
    _cache_store(key, payload)
    return payload


def _array(values: list[str]) -> str:
    """Modrinth expects JSON-encoded arrays in query parameters."""
    return json.dumps(values)


def _gallery_image(hit: dict) -> str | None:
    """First URL in a search hit's ``featured_gallery`` (string or object items)."""
    gallery = hit.get("featured_gallery")
    if not isinstance(gallery, list):
        return None
    for item in gallery:
        if isinstance(item, str) and item:
            return item
        if isinstance(item, dict):
            url = item.get("url") or item.get("image_url")
            if isinstance(url, str) and url:
                return url
    return None


def _game_version(server_type: int | ServerType | str, version: str) -> str:
    """Minecraft version Modrinth understands.

    Modded catalogs store combined ids such as ``1.20.1-47.3.0`` (Minecraft
    plus the mod loader build). Modrinth only knows the Minecraft part.
    """
    if version and _server_type(server_type) in MODDED_TYPES:
        return minecraft_version(version)
    return version


def _facets(kind: str, version: str, loaders: tuple[str, ...]) -> str:
    facets: list[list[str]] = [[f"project_type:{kind}"]]
    if version:
        facets.append([f"versions:{version}"])
    if loaders:
        facets.append([f"categories:{loader}" for loader in loaders])
    return _array(facets)


def search(query: str, server_type: int | ServerType | str, version: str, *,
           limit: int = 20, timeout: float = 15, kind: str | None = None,
           popular: bool = False, offset: int = 0) -> list[AddonResult]:
    """Search plugins/mods that really have a file for this server."""
    kind = kind or project_kind(server_type)
    loaders = loaders_for(server_type, kind)
    if not loaders:
        return []
    version = _game_version(server_type, version)

    params: dict = {
        "limit": max(1, min(limit, 100)),
        "index": "downloads" if popular or not query else "relevance",
        "facets": _facets(kind, version, loaders),
    }
    if query:
        params["query"] = query
    if offset > 0:  # Modrinth rejects offset=0 on some endpoints; omit it for page 1
        params["offset"] = offset

    payload = _get_json("search", params, timeout=timeout)
    hits = payload.get("hits", []) if isinstance(payload, dict) else []
    found: list[AddonResult] = []
    for hit in hits if isinstance(hits, list) else []:
        if not isinstance(hit, dict):
            continue
        project_id = str(hit.get("project_id") or "")
        if not project_id:
            continue
        found.append(AddonResult(
            id=project_id,
            title=str(hit.get("title") or project_id),
            description=str(hit.get("description") or ""),
            downloads=int(hit.get("downloads") or 0),
            project_type=str(hit.get("project_type") or kind),
            icon_url=hit.get("icon_url") or None,
            kind=kind,
            image_url=_gallery_image(hit),
            slug=str(hit.get("slug") or ""),
        ))

    # Search facets are project-wide: check the actual version files before
    # showing a project. The fetch runs in parallel so the page stays quick.
    compatible: list[AddonResult] = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(found)))) as pool:
        futures = {
            pool.submit(versions, result.id, server_type, version, kind=kind,
                        timeout=timeout): result
            for result in found
        }
        for future, result in futures.items():
            try:
                found_versions = future.result()
            except DownloadError:
                continue
            if found_versions:
                compatible.append(replace(result, compatible_versions=tuple(found_versions)))
    return compatible


def popular(server_type: int | ServerType | str, version: str, *,
            limit: int = 12, timeout: float = 15,
            kind: str | None = None, offset: int = 0) -> list[AddonResult]:
    """Most downloaded compatible projects, shown without a search query."""
    return search("", server_type, version, limit=limit, timeout=timeout,
                  kind=kind, popular=True, offset=offset)


def _version_from_item(item: dict, project_id: str, kind: str) -> AddonVersion:
    """Build an :class:`AddonVersion` from a Modrinth version payload."""
    game_versions = [str(v) for v in item.get("game_versions", [])]
    loaders = [str(v) for v in item.get("loaders", [])]
    files = [f for f in item.get("files", []) if isinstance(f, dict) and f.get("url")]
    if not files:
        raise DownloadError("A Modrinth version has no downloadable file")
    file = next((f for f in files if f.get("primary")), files[0])
    hashes = file.get("hashes") if isinstance(file, dict) else None
    dependencies: list[AddonDependency] = []
    for dep in item.get("dependencies", []) or []:
        if not isinstance(dep, dict):
            continue
        dep_project = str(dep.get("project_id") or "")
        dep_name = str(dep.get("file_name") or dep_project)
        if not dep_name:
            continue
        dependencies.append(AddonDependency(
            name=dep_name,
            project_id=dep_project,
            version_id=str(dep.get("version_id") or ""),
            required=str(dep.get("dependency_type") or "") == "required",
            source="modrinth",
        ))
    return AddonVersion(
        id=str(item.get("id") or ""),
        name=str(item.get("name") or "Version"),
        version_number=str(item.get("version_number") or ""),
        game_version=", ".join(game_versions),
        loader=", ".join(loaders),
        file_name=str(file.get("filename") or "addon.jar"),
        download_url=str(file["url"]),
        sha512=str(hashes.get("sha512")) if isinstance(hashes, dict) and hashes.get("sha512") else None,
        kind=kind,
        project_id=str(project_id),
        dependencies=tuple(dependencies),
    )


def versions(project_id: str, server_type: int | ServerType | str, version: str, *,
             timeout: float = 15, kind: str | None = None) -> list[AddonVersion]:
    """Installable versions of ``project_id`` for the server loader/version."""
    kind = kind or project_kind(server_type)
    allowed = loaders_for(server_type, kind)
    if not allowed:
        return []
    version = _game_version(server_type, version)
    params: dict = {"loaders": _array(list(allowed))}
    if version:
        params["game_versions"] = _array([version])
    payload = _get_json(f"project/{project_id}/version", params, timeout=timeout)
    if not isinstance(payload, list):
        raise DownloadError("Invalid versions response from Modrinth")

    result: list[AddonVersion] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        game_versions = [str(v) for v in item.get("game_versions", [])]
        if version and version not in game_versions:
            continue
        item_loaders = [str(v) for v in item.get("loaders", [])]
        if not any(loader in allowed for loader in item_loaders):
            continue
        try:
            result.append(_version_from_item(item, project_id, kind))
        except DownloadError:
            continue
    return result


def version_by_hash(digest: str, algorithm: str = "sha512", *, kind: str = "",
                    timeout: float = 15) -> AddonVersion | None:
    """The exact Modrinth version owning a file hash, if the project is known."""
    try:
        payload = _get_json(f"version_file/{digest}",
                            {"algorithm": algorithm}, timeout=timeout)
    except DownloadError:
        return None
    if not isinstance(payload, dict):
        return None
    try:
        return _version_from_item(payload, str(payload.get("project_id") or ""), kind)
    except DownloadError:
        return None


def project(project_id: str, *, timeout: float = 15) -> dict | None:
    """Project details (title, slug, description...) for an id or slug."""
    try:
        payload = _get_json(f"project/{project_id}", timeout=timeout)
    except DownloadError:
        return None
    return payload if isinstance(payload, dict) else None


def _sanitize_file_name(name: str) -> str:
    cleaned = "".join("_" if c in '\\/:*?"<>|' else c for c in name).strip()
    return cleaned or "addon.jar"


def _digest(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha512(path: Path) -> str:
    return _digest(path, "sha512")


def _locked_file(error: OSError) -> bool:
    """Whether ``error`` means another process is holding the target file."""
    winerror = getattr(error, "winerror", None)
    return (winerror in (5, 32)
            or error.errno in (errno.EACCES, errno.EPERM, errno.EBUSY))


def _replace_or_defer(stage: Path, target: Path) -> bool:
    """Apply a staged file now, or return True when it must wait for a restart."""
    try:
        try:
            os.replace(stage, target)
        except OSError as error:
            if not _locked_file(error):
                raise
            # Read-only attributes are another common Windows cause. Try once
            # after adding the write bit, then defer if the file is still locked.
            original_mode = None
            try:
                if target.exists():
                    original_mode = target.stat().st_mode
                    os.chmod(target, original_mode | stat.S_IWRITE)
                os.replace(stage, target)
            except OSError as retry_error:
                if original_mode is not None:
                    try:
                        os.chmod(target, original_mode)
                    except OSError:
                        pass
                if not _locked_file(retry_error):
                    raise
                return True
    except Exception:
        stage.unlink(missing_ok=True)
        raise
    return False


def install_addon(server: MinecraftServer, addon: AddonVersion, *,
                  timeout: float = 30, replace: Path | InstalledAddon | None = None) -> InstallOutcome:
    """Download, verify and install one addon, deferring locked files safely.

    A running Minecraft server keeps open handles on the jars it loaded. On
    Windows that makes ``os.replace`` fail with WinError 5/32, so the verified
    file is staged and applied by :func:`flush_installs` at the next start/stop.
    """
    folder = addon_dir(server.config.server_type, server.server_dir, addon.kind or None)
    folder.mkdir(parents=True, exist_ok=True)
    name = _sanitize_file_name(addon.file_name)
    if not name.lower().endswith((".jar", ".zip")):
        name += ".jar"
    target = folder / name
    stage = target.with_name(target.name + STAGE_SUFFIX)
    marker = target.with_name(target.name + INSTALL_PENDING_SUFFIX)
    old_target = _target_path(replace) if replace is not None else None
    with _LOCK:
        try:
            download_file(addon.download_url, stage, timeout=timeout)
            if addon.sha512 and not hmac.compare_digest(
                    addon.sha512.lower(), _sha512(stage)):
                raise DownloadError(f"SHA-512 mismatch for {name}; the file was not installed")
            if addon.sha1 and not hmac.compare_digest(
                    addon.sha1.lower(), _digest(stage, "sha1")):
                raise DownloadError(f"SHA-1 mismatch for {name}; the file was not installed")
            # Re-installing cancels a previous deferred uninstall.
            target.with_name(target.name + PENDING_SUFFIX).unlink(missing_ok=True)
            deferred = bool(getattr(server, "is_active", False))
            if not deferred:
                deferred = _replace_or_defer(stage, target)
            meta = {
                "project_id": addon.project_id or (addon.id.split(":")[0] if ":" in addon.id else ""),
                "project_title": addon.project_title,
                "version_id": addon.id,
                "version_number": addon.version_number,
                "file_name": name,
                "kind": addon.kind,
                "source": addon.source or "modrinth",
            }
            if deferred:
                marker.write_text(json.dumps({
                    "file_name": name,
                    "sha512": addon.sha512 or "",
                    **meta,
                }), encoding="utf-8")
            else:
                marker.unlink(missing_ok=True)
                write_meta(target, meta)
            if old_target is not None and old_target.resolve() != target.resolve():
                # Replace old jar on next start/stop to avoid duplicates and locked jars.
                queue_uninstall(server, old_target)
        except Exception:
            stage.unlink(missing_ok=True)
            raise
        return InstallOutcome(target, deferred)


def install(server: MinecraftServer, addon: AddonVersion, *, timeout: float = 30,
            replace: Path | InstalledAddon | None = None) -> Path:
    """Download one addon into the server's plugins/mods folder, verifying its hash."""
    return install_addon(server, addon, timeout=timeout, replace=replace).path


def import_file(server: MinecraftServer, source: Path | str, kind: str) -> InstallOutcome:
    """Copy a local mod/plugin file into the server, deferring locked files.

    The user already has the file, so there is no download or hash check here.
    A running server gets the file staged next to its target and applied on the
    next start/stop, exactly like a catalog install.
    """
    source = Path(source)
    folder = addon_dir(server.config.server_type, server.server_dir, kind)
    folder.mkdir(parents=True, exist_ok=True)
    name = _sanitize_file_name(source.name)
    if not name.lower().endswith((".jar", ".zip")):
        name += ".jar"
    target = folder / name
    stage = target.with_name(target.name + STAGE_SUFFIX)
    marker = target.with_name(target.name + INSTALL_PENDING_SUFFIX)
    with _LOCK:
        try:
            if source.resolve() == target.resolve():
                marker.unlink(missing_ok=True)
                return InstallOutcome(target, False)
            shutil.copy2(source, stage)
            target.with_name(target.name + PENDING_SUFFIX).unlink(missing_ok=True)
            deferred = bool(getattr(server, "is_active", False))
            if not deferred:
                deferred = _replace_or_defer(stage, target)
            if deferred:
                marker.write_text(json.dumps({
                    "file_name": name,
                    "sha512": _sha512(stage),
                }), encoding="utf-8")
            else:
                marker.unlink(missing_ok=True)
        except Exception:
            stage.unlink(missing_ok=True)
            raise
        return InstallOutcome(target, deferred)


def is_install_pending(path: Path | str) -> bool:
    """True when a verified addon is staged for the next server start/stop."""
    return Path(str(path) + INSTALL_PENDING_SUFFIX).exists()


def _target_path(addon: Path | InstalledAddon) -> Path:
    """Accept either an :class:`InstalledAddon` or its path in the queue helpers."""
    return Path(addon.path if isinstance(addon, InstalledAddon) else addon)


def _marker_for(path: Path) -> Path:
    return path.with_name(path.name + PENDING_SUFFIX)


def _meta_path(path: Path | str) -> Path:
    return Path(str(path) + META_SUFFIX)


def read_meta(addon: Path | InstalledAddon) -> dict[str, str]:
    """Return the Breeze sidecar metadata for an installed addon, if any."""
    path = _target_path(addon)
    meta = _meta_path(path)
    if not meta.is_file():
        return {}
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, (str, int, float, bool))}


def write_meta(addon: Path | InstalledAddon, data: dict[str, str]) -> Path:
    path = _target_path(addon)
    meta = _meta_path(path)
    meta.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def queue_uninstall(server: MinecraftServer, addon: Path | InstalledAddon) -> Path:
    """Mark an installed file for removal without touching the jar/zip itself."""
    target = _target_path(addon)
    marker = _marker_for(target)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(target.name, encoding="utf-8")
    return marker


def is_pending(path: Path | str) -> bool:
    """True when a deferred-uninstall marker sits next to ``path``."""
    return _marker_for(Path(path)).exists()


def flush_uninstalls(server: MinecraftServer) -> list[Path]:
    """Delete all queued addons (and their markers) in ``plugins/`` and ``mods/``.

    Missing files and filesystem errors are ignored so a server can always
    start or stop; the processed target paths are returned.
    """
    removed: list[Path] = []
    for kind in ("plugin", "mod"):
        folder = addon_dir(server.config.server_type, server.server_dir, kind)
        if not folder.is_dir():
            continue
        try:
            markers = list(folder.glob(f"*{PENDING_SUFFIX}"))
        except OSError:
            continue
        for marker in markers:
            name = marker.name
            if not name.endswith(PENDING_SUFFIX):
                continue
            target = marker.with_name(name[:-len(PENDING_SUFFIX)])
            try:
                if target.suffix.lower() in {".jar", ".zip"}:
                    target.unlink(missing_ok=True)
                    _meta_path(target).unlink(missing_ok=True)
                marker.unlink(missing_ok=True)
            except OSError:
                continue
            removed.append(target)
    return removed


def pending_installs(server: MinecraftServer) -> list[Path]:
    """Final paths of verified addons waiting for the next start/stop."""
    result: list[Path] = []
    for kind in ("plugin", "mod"):
        folder = addon_dir(server.config.server_type, server.server_dir, kind)
        if not folder.is_dir():
            continue
        for marker in folder.glob(f"*{INSTALL_PENDING_SUFFIX}"):
            name = marker.name[:-len(INSTALL_PENDING_SUFFIX)]
            if name.endswith((".jar", ".zip")):
                result.append(marker.with_name(name))
    return sorted(result, key=lambda path: str(path).lower())


def flush_installs(server: MinecraftServer) -> list[Path]:
    """Apply verified addons staged while the server was running.

    Kept deliberately fast and local: this runs from a synchronous state-change
    listener, before the next server start loads its jars. Failures leave both
    the stage and the marker in place so the next transition can retry.
    """
    applied: list[Path] = []
    with _LOCK:
        for kind in ("plugin", "mod"):
            folder = addon_dir(server.config.server_type, server.server_dir, kind)
            if not folder.is_dir():
                continue
            try:
                markers = list(folder.glob(f"*{INSTALL_PENDING_SUFFIX}"))
            except OSError:
                continue
            for marker in markers:
                name = marker.name[:-len(INSTALL_PENDING_SUFFIX)]
                if not name.endswith((".jar", ".zip")):
                    continue
                target = marker.with_name(name)
                stage = marker.with_name(name + STAGE_SUFFIX)
                if not stage.is_file():
                    marker.unlink(missing_ok=True)
                    continue
                try:
                    metadata = json.loads(marker.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    metadata = {}
                expected = str(metadata.get("sha512") or "").lower()
                try:
                    if expected and not hmac.compare_digest(expected, _sha512(stage)):
                        continue
                    os.replace(stage, target)
                    target.with_name(target.name + PENDING_SUFFIX).unlink(missing_ok=True)
                    marker.unlink(missing_ok=True)
                    meta = {k: str(v) for k, v in metadata.items() if isinstance(v, (str, int, float, bool))}
                    if meta:
                        write_meta(target, meta)
                except OSError:
                    continue
                applied.append(target)
    return applied


def installed(server: MinecraftServer, kind: str | None = None) -> list[InstalledAddon]:
    """Plugin/mod files already in the server folder, sorted by name."""
    folder = addon_dir(server.config.server_type, server.server_dir, kind)
    if not folder.is_dir():
        return []
    result = []
    for path in folder.iterdir():
        if path.is_file() and path.suffix.lower() in {".jar", ".zip"} and not is_pending(path):
            meta = read_meta(path)
            result.append(InstalledAddon(
                path.name, path.stat().st_size, path,
                project_id=str(meta.get("project_id") or ""),
                project_title=str(meta.get("project_title") or ""),
                version_id=str(meta.get("version_id") or ""),
                version_number=str(meta.get("version_number") or ""),
                source=str(meta.get("source") or "modrinth"),
            ))
    return sorted(result, key=lambda addon: addon.file_name.lower())
