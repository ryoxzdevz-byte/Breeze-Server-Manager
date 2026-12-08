"""CurseForge catalog for the Mods/Plugins browser.

CurseForge's official API needs a private key, so Breeze uses the public
``api.curse.tools`` mirror of the same v1 API. Results are converted to the
Modrinth dataclasses, keeping search, install and update logic shared.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote

import requests

from breeze_core import ServerType
from breeze_core.exceptions import DownloadError

from breeze.core import modrinth

API_BASE = "https://api.curse.tools/v1/cf"
GAME_ID = 432  # Minecraft
CLASS_IDS = {"mod": 6, "plugin": 5}
MOD_LOADER_TYPES = {
    ServerType.FORGE: 1,
    ServerType.FABRIC: 4,
    ServerType.QUILT: 5,
    ServerType.NEOFORGE: 6,
    ServerType.MOHIST: 1,
    ServerType.MAGMA: 1,
}
LABEL = "CurseForge"


def _get_json(endpoint: str, params: dict | None = None, *, timeout: float) -> object:
    key = ("curseforge", *modrinth._cache_key(endpoint, params))
    cached = modrinth._cache_lookup(key)
    if cached is not None:
        return cached
    headers = {"User-Agent": modrinth.USER_AGENT, "Accept": "application/json"}
    try:
        response = modrinth._http.get(
            f"{API_BASE}/{endpoint.lstrip('/')}", params=params, headers=headers,
            timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as e:
        raise DownloadError(f"Can't load data from CurseForge: {e}") from e
    modrinth._cache_store(key, payload)
    return payload


def _post_json(endpoint: str, body: dict, *, timeout: float) -> object:
    """POST to CurseForge (used by the fingerprint lookup)."""
    key = ("curseforge-post", endpoint, json.dumps(body, sort_keys=True))
    cached = modrinth._cache_lookup(key)
    if cached is not None:
        return cached
    headers = {"User-Agent": modrinth.USER_AGENT, "Accept": "application/json"}
    try:
        response = modrinth._http.post(
            f"{API_BASE}/{endpoint.lstrip('/')}", json=body, headers=headers,
            timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as e:
        raise DownloadError(f"Can't load data from CurseForge: {e}") from e
    modrinth._cache_store(key, payload)
    return payload


def _loader_type(server_type, kind: str) -> int | None:
    if kind != "mod":
        return None
    return MOD_LOADER_TYPES.get(modrinth._server_type(server_type))


def _image(data: dict, key: str) -> str | None:
    value = data.get(key)
    if isinstance(value, dict):
        for candidate in ("thumbnailUrl", "url"):
            if isinstance(value.get(candidate), str) and value[candidate]:
                return value[candidate]
    return None


def _gallery(data: dict) -> str | None:
    screenshots = data.get("screenshots")
    if not isinstance(screenshots, list):
        return None
    for shot in screenshots:
        if not isinstance(shot, dict):
            continue
        for key in ("thumbnailUrl", "url"):
            value = shot.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def search(query: str, server_type, version: str, *,
           limit: int = 20, timeout: float = 15, kind: str | None = None,
           popular: bool = False, offset: int = 0) -> list[modrinth.AddonResult]:
    """Search CurseForge mods/plugins for this server type and version."""
    kind = kind or modrinth.project_kind(server_type)
    if not modrinth.loaders_for(server_type, kind):
        return []  # e.g. mods on a Paper server: the page shows a clear hint
    params: dict = {
        "gameId": GAME_ID,
        "classId": CLASS_IDS.get(kind, 6),
        "index": max(0, offset),
        "pageSize": max(1, min(limit, 50)),
        "sortField": 6 if popular or not query else 2,
        "sortOrder": "desc",
    }
    if query:
        params["searchFilter"] = query
    game_version = modrinth._game_version(server_type, version)
    if game_version:
        params["gameVersion"] = game_version
    loader = _loader_type(server_type, kind)
    if loader is not None:
        params["modLoaderType"] = loader

    payload = _get_json("mods/search", params, timeout=timeout)
    items = payload.get("data", []) if isinstance(payload, dict) else []
    found: list[modrinth.AddonResult] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        project_id = str(item["id"])
        found.append(modrinth.AddonResult(
            id=project_id,
            title=str(item.get("name") or project_id),
            description=str(item.get("summary") or ""),
            downloads=int(item.get("downloadCount") or 0),
            project_type=kind,
            icon_url=_image(item, "logo"),
            kind=kind,
            image_url=_gallery(item),
            slug=str(item.get("slug") or ""),
            source="curseforge",
        ))
    return found


def popular(server_type, version: str, *, limit: int = 12, timeout: float = 15,
            kind: str | None = None, offset: int = 0) -> list[modrinth.AddonResult]:
    """Most downloaded compatible CurseForge projects."""
    return search("", server_type, version, limit=limit, timeout=timeout,
                  kind=kind, popular=True, offset=offset)


def _download_url(item: dict) -> str:
    direct = item.get("downloadUrl")
    if isinstance(direct, str) and direct:
        return direct
    # Some authors opt out of the API URL; the CDN layout still follows the id.
    file_id = int(item.get("id") or 0)
    name = quote(str(item.get("fileName") or "addon.jar"))
    return f"https://mediafilez.forgecdn.net/files/{file_id // 1000}/{file_id % 1000}/{name}"


def _hash(item: dict, algorithm: int) -> str | None:
    hashes = item.get("hashes")
    if not isinstance(hashes, list):
        return None
    for entry in hashes:
        if isinstance(entry, dict) and entry.get("algo") == algorithm:
            value = entry.get("value")
            if isinstance(value, str) and value:
                return value
    return None


def _file_version(item: dict, project_id: str, kind: str) -> modrinth.AddonVersion:
    """Convert one CurseForge file payload into the shared AddonVersion shape."""
    game_versions = [str(v) for v in item.get("gameVersions", [])]
    loaders = [v for v in game_versions if not re.match(r"^\d", v)]
    name = str(item.get("displayName") or item.get("fileName") or "Version")
    dependencies: list[modrinth.AddonDependency] = []
    for dep in item.get("dependencies", []) or []:
        if not isinstance(dep, dict):
            continue
        mod_id = str(dep.get("modId") or "")
        # 3 = RequiredDependency; optional/tool/incompatible relations are skipped.
        if mod_id and int(dep.get("relationType") or 0) == 3:
            dependencies.append(modrinth.AddonDependency(
                name=mod_id, project_id=mod_id, required=True,
                source="curseforge"))
    return modrinth.AddonVersion(
        id=str(item["id"]),
        name=name,
        version_number=name,
        game_version=", ".join(game_versions),
        loader=", ".join(loaders),
        file_name=str(item.get("fileName") or "addon.jar"),
        download_url=_download_url(item),
        sha1=_hash(item, 1),
        kind=kind,
        project_id=str(project_id),
        source="curseforge",
        dependencies=tuple(dependencies),
    )


def versions(project_id: str, server_type, version: str, *,
             timeout: float = 15, kind: str | None = None
             ) -> list[modrinth.AddonVersion]:
    """Files of a CurseForge project that match the server loader/version."""
    kind = kind or modrinth.project_kind(server_type)
    if not modrinth.loaders_for(server_type, kind):
        return []
    params: dict = {"index": 0, "pageSize": 50}
    game_version = modrinth._game_version(server_type, version)
    if game_version:
        params["gameVersion"] = game_version
    loader = _loader_type(server_type, kind)
    if loader is not None:
        params["modLoaderType"] = loader
    payload = _get_json(f"mods/{project_id}/files", params, timeout=timeout)
    items = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(items, list):
        raise DownloadError("Invalid versions response from CurseForge")

    result: list[modrinth.AddonVersion] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        game_versions = [str(v) for v in item.get("gameVersions", [])]
        if game_version and game_version not in game_versions:
            continue
        try:
            result.append(_file_version(item, project_id, kind))
        except KeyError:
            continue
    result.sort(key=lambda item: int(item.id or 0), reverse=True)
    return result


_fingerprints_supported: bool | None = None


def version_by_fingerprint(fingerprint: int, *, kind: str = "",
                           timeout: float = 15
                           ) -> tuple[str, modrinth.AddonVersion] | None:
    """Exact CurseForge project/file for a Murmur2 fingerprint.

    The public mirror doesn't expose the official POST endpoint, so an
    unsupported answer is remembered and later imports skip the request.
    """
    global _fingerprints_supported  # pylint: disable=global-statement
    if _fingerprints_supported is False:
        return None
    try:
        payload = _post_json(
            "mods/fingerprints",
            {"gameId": GAME_ID, "fingerprints": [int(fingerprint)]},
            timeout=timeout)
    except DownloadError:
        _fingerprints_supported = False
        return None
    _fingerprints_supported = True
    data = payload.get("data") if isinstance(payload, dict) else None
    matches = data.get("exactMatches") if isinstance(data, dict) else None
    for match in matches if isinstance(matches, list) else []:
        if not isinstance(match, dict):
            continue
        file = match.get("file")
        if not isinstance(file, dict) or not file.get("id"):
            continue
        project_id = str(match.get("id") or file.get("modId") or "")
        if not project_id:
            continue
        return project_id, _file_version(file, project_id, kind)
    return None


def project(project_id: str, *, timeout: float = 15) -> dict | None:
    """CurseForge project details for a numeric project id."""
    try:
        payload = _get_json(f"mods/{project_id}", timeout=timeout)
    except DownloadError:
        return None
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else None


def installed_ids(server) -> set[str]:
    """Project ids of the installed CurseForge addons (for search highlighting)."""
    ids: set[str] = set()
    for kind in ("plugin", "mod"):
        for addon in modrinth.installed(server, kind):
            meta = modrinth.read_meta(addon)
            if str(meta.get("source") or "") == "curseforge" and meta.get("project_id"):
                ids.add(str(meta["project_id"]))
    return ids


def describe() -> str:
    return LABEL


__all__ = [
    "LABEL", "describe", "installed_ids", "popular", "project", "search",
    "version_by_fingerprint", "versions",
]
