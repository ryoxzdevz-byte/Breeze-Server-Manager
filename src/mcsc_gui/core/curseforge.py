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

from mcsc import ServerType
from mcsc.exceptions import DownloadError

from mcsc_gui.core import modrinth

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
        loaders = [v for v in game_versions if not re.match(r"^\d", v)]
        name = str(item.get("displayName") or item.get("fileName") or "Version")
        result.append(modrinth.AddonVersion(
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
        ))
    result.sort(key=lambda item: int(item.id or 0), reverse=True)
    return result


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
    "LABEL", "describe", "installed_ids", "popular", "search", "versions",
]
