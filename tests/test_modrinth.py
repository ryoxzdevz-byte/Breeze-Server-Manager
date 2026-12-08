"""Modrinth client: strict compatibility, split kinds and verified installs."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from breeze_core import ServerType
from breeze_core.exceptions import DownloadError

from breeze.core import modrinth


def test_loader_and_kind_mapping():
    assert modrinth.supports_mods(ServerType.FABRIC)
    assert modrinth.supports_mods(ServerType.MOHIST)
    assert not modrinth.supports_mods(ServerType.PAPER)
    assert modrinth.project_kind(ServerType.PAPER) == "plugin"
    assert modrinth.project_kind(ServerType.FORGE) == "mod"
    assert modrinth.loader_for(ServerType.PURPUR) == "purpur"
    assert modrinth.loaders_for(ServerType.PURPUR) == ("purpur", "paper")
    assert modrinth.loader_for(ServerType.NEOFORGE) == "neoforge"
    assert modrinth.loader_for(ServerType.MAGMA) == "forge"
    assert modrinth.available_kinds(ServerType.PAPER) == ("plugin",)
    assert modrinth.available_kinds(ServerType.MOHIST) == ("plugin", "mod")
    assert modrinth.available_kinds(ServerType.VANILLA) == ()
    assert modrinth.describe_kind(ServerType.PAPER) == "Paper · plugin"


def test_catalog_answers_are_cached_and_clearable(monkeypatch):
    """The second catalog visit must not hit the network again."""
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"hits": [{"project_id": "cached", "title": "Cached"}]}

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params))
        return Response()

    monkeypatch.setattr(modrinth._http, "get", fake_get)
    modrinth.clear_cache()

    first = modrinth._get_json("search", {"limit": 20}, timeout=5)
    second = modrinth._get_json("search", {"limit": 20}, timeout=5)

    assert first is second
    assert len(calls) == 1

    modrinth.clear_cache()
    modrinth._get_json("search", {"limit": 20}, timeout=5)
    assert len(calls) == 2


def test_search_uses_facets_and_filters_by_real_version_files(monkeypatch):
    calls = []
    payloads = {
        "essential": [{
            "id": "v1", "name": "Essentials 1", "version_number": "1.0",
            "game_versions": ["1.21.4"], "loaders": ["paper", "purpur"],
            "files": [{"filename": "Essentials.jar", "url": "https://cdn.test/essentials.jar",
                       "hashes": {"sha512": "abc"}}],
        }],
        "folia-only": [{
            "id": "v2", "name": "Folia only", "version_number": "2.0",
            "game_versions": ["1.21.4"], "loaders": ["folia"],
            "files": [{"filename": "folia.jar", "url": "https://cdn.test/folia.jar"}],
        }],
    }

    def fake_get_json(endpoint, params=None, *, timeout):
        calls.append((endpoint, params, timeout))
        if endpoint == "search":
            return {"hits": [
                {"project_id": "essential", "title": "Essentials", "description": "Core plugin",
                 "downloads": 1234, "project_type": "mod", "icon_url": "https://cdn.test/icon.png",
                 "featured_gallery": [{"url": "https://cdn.test/featured.png"}]},
                {"project_id": "folia-only", "title": "Folia only", "description": "No Purpur build",
                 "downloads": 9999, "project_type": "mod"},
            ]}
        project_id = endpoint.split("/")[1]
        return payloads[project_id]

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    results = modrinth.search("ess", ServerType.PURPUR, "1.21.4")

    assert [result.title for result in results] == ["Essentials"]
    assert results[0].icon_url == "https://cdn.test/icon.png"
    assert results[0].image_url == "https://cdn.test/featured.png"
    assert results[0].compatible_versions[0].sha512 == "abc"

    search_params = calls[0][1]
    assert search_params["query"] == "ess"
    assert search_params["index"] == "relevance"
    facets = json.loads(search_params["facets"])
    assert ["project_type:plugin"] in facets
    assert ["versions:1.21.4"] in facets
    assert ["categories:purpur", "categories:paper"] in facets

    version_calls = [params for endpoint, params, _ in calls if endpoint != "search"]
    assert version_calls
    assert all(json.loads(params["loaders"]) == ["purpur", "paper"] for params in version_calls)
    assert all(json.loads(params["game_versions"]) == ["1.21.4"] for params in version_calls)


def test_forge_combined_version_is_normalized_for_modrinth(monkeypatch):
    """New Forge servers store '1.20.1-47.3.0', which Modrinth doesn't know."""
    calls = []

    def fake_get_json(endpoint, params=None, *, timeout):
        calls.append((endpoint, params))
        if endpoint == "search":
            return {"hits": [{"project_id": "jei", "title": "JEI"}]}
        return [{
            "id": "v1", "name": "JEI", "version_number": "1.0",
            "game_versions": ["1.20.1"], "loaders": ["forge"],
            "files": [{"filename": "jei.jar", "url": "https://cdn.test/jei.jar"}],
        }]

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    results = modrinth.search("jei", ServerType.FORGE, "1.20.1-47.3.0")

    assert [result.title for result in results] == ["JEI"]
    assert ["versions:1.20.1"] in json.loads(calls[0][1]["facets"])
    version_params = [params for endpoint, params in calls if endpoint != "search"]
    assert version_params
    assert all(json.loads(params["game_versions"]) == ["1.20.1"] for params in version_params)


def test_popular_search_has_no_query_and_sorts_by_downloads(monkeypatch):
    params_seen = []

    def fake_get_json(endpoint, params=None, *, timeout):
        if endpoint == "search":
            params_seen.append(params)
            return {"hits": []}
        return []

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    assert modrinth.popular(ServerType.FABRIC, "1.21.4") == []
    assert "query" not in params_seen[0]
    assert params_seen[0]["index"] == "downloads"


def test_page_two_sends_offset_only_when_requested(monkeypatch):
    """Paging must reach Modrinth; page 1 must not send an offset parameter."""
    params_seen = []

    def fake_get_json(endpoint, params=None, *, timeout):
        if endpoint == "search":
            params_seen.append(dict(params or {}))
            return {"hits": []}
        return []

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    assert modrinth.popular(ServerType.FABRIC, "1.21.4", limit=8) == []
    assert modrinth.popular(ServerType.FABRIC, "1.21.4", limit=8, offset=8) == []
    assert modrinth.search("shader", ServerType.FABRIC, "1.21.4",
                           limit=8, offset=8) == []

    assert "offset" not in params_seen[0]
    assert params_seen[1]["offset"] == 8
    assert params_seen[2]["offset"] == 8
    assert params_seen[2]["query"] == "shader"
    assert all(params["limit"] == 8 for params in params_seen)


def test_versions_rejects_wrong_game_version_and_loader(monkeypatch):
    def fake_get_json(endpoint, params=None, *, timeout):
        return [{
            "id": "v1", "name": "Wrong version", "version_number": "1.0",
            "game_versions": ["1.20.1"], "loaders": ["forge"],
            "files": [{"filename": "old.jar", "url": "https://cdn.test/old.jar"}],
        }, {
            "id": "v2", "name": "Right version", "version_number": "2.0",
            "game_versions": ["1.21.4"], "loaders": ["forge"],
            "files": [{"filename": "new.jar", "url": "https://cdn.test/new.jar"}],
        }]

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    found = modrinth.versions("some-mod", ServerType.FORGE, "1.21.4")
    assert [item.version_number for item in found] == ["2.0"]


def test_install_verifies_hash_and_lists_files(monkeypatch, tmp_path):
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.PAPER),
                             server_dir=tmp_path)
    content = b"a plugin jar"
    digest = hashlib.sha512(content).hexdigest()
    addon = modrinth.AddonVersion(
        id="v1", name="Addon", version_number="1.0", game_version="1.21.4",
        loader="paper", file_name="addon.jar", download_url="https://cdn.test/addon.jar",
        sha512=digest,
    )

    def fake_download(url, destination, *, timeout):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination

    monkeypatch.setattr(modrinth, "download_file", fake_download)
    path = modrinth.install(server, addon)
    assert path == tmp_path / "plugins" / "addon.jar"
    assert [item.file_name for item in modrinth.installed(server)] == ["addon.jar"]

    bad = modrinth.AddonVersion(**{**addon.__dict__, "sha512": "0" * 128})
    with pytest.raises(DownloadError, match="SHA-512 mismatch"):
        modrinth.install(server, bad)
    assert path.read_bytes() == content

    modded = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.FABRIC),
                             server_dir=tmp_path)
    assert modrinth.addon_dir(modded.config.server_type, modded.server_dir) == tmp_path / "mods"
    assert modrinth.addon_dir(ServerType.MOHIST, tmp_path, "plugin") == tmp_path / "plugins"


def test_gallery_strings_and_positional_addon_results_stay_compatible(monkeypatch):
    """featured_gallery is parsed; adding image_url did not shift existing fields."""
    def fake_get_json(endpoint, params=None, *, timeout):
        if endpoint == "search":
            return {"hits": [{
                "project_id": "gallery-mod", "title": "Gallery", "description": "Mod",
                "featured_gallery": ["https://cdn.test/shot.png", "https://cdn.test/second.png"],
            }]}
        return [{
            "id": "v1", "name": "Version", "version_number": "1.0",
            "game_versions": ["1.21.4"], "loaders": ["forge"],
            "files": [{"filename": "gallery.jar", "url": "https://cdn.test/gallery.jar"}],
        }]

    monkeypatch.setattr(modrinth, "_get_json", fake_get_json)
    [result] = modrinth.search("gallery", ServerType.FORGE, "1.21.4")
    assert result.image_url == "https://cdn.test/shot.png"
    assert result.icon_url is None

    legacy = modrinth.AddonResult("id", "Title", "Desc", 7, "mod", "icon.png", "mod", ())
    assert (legacy.downloads, legacy.project_type, legacy.icon_url, legacy.kind) == (
        7, "mod", "icon.png", "mod")
    assert legacy.image_url is None


def test_curseforge_install_keeps_source_and_checks_sha1(monkeypatch, tmp_path):
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.PAPER),
                             server_dir=tmp_path)
    content = b"curseforge plugin"
    addon = modrinth.AddonVersion(
        id="123", name="CF Addon", version_number="1.0", game_version="1.21.4",
        loader="paper", file_name="cf.jar", download_url="https://cdn.test/cf.jar",
        sha1=hashlib.sha1(content).hexdigest(), kind="plugin",
        project_id="999", project_title="CF Addon", source="curseforge",
    )

    def fake_download(_url, destination, *, timeout):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination

    monkeypatch.setattr(modrinth, "download_file", fake_download)
    path = modrinth.install(server, addon)
    installed = modrinth.installed(server)

    assert installed[0].source == "curseforge"
    assert installed[0].project_title == "CF Addon"
    assert modrinth.read_meta(path)["source"] == "curseforge"

    bad = modrinth.AddonVersion(**{**addon.__dict__, "sha1": "0" * 40})
    with pytest.raises(DownloadError, match="SHA-1 mismatch"):
        modrinth.install(server, bad)


def test_uninstall_is_queued_with_a_marker_and_flushed_on_restart(tmp_path):
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.MOHIST),
                             server_dir=tmp_path)
    plugin = tmp_path / "plugins" / "a-plugin.jar"
    mod = tmp_path / "mods" / "a-mod.zip"
    ghost = tmp_path / "plugins" / "ghost.zip"
    for path in (plugin, mod):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"jar")

    plugin_marker = modrinth.queue_uninstall(server, modrinth.InstalledAddon(
        plugin.name, 3, plugin))
    mod_marker = modrinth.queue_uninstall(server, mod)
    ghost_marker = modrinth.queue_uninstall(server, ghost)

    assert plugin_marker == plugin.with_name(plugin.name + modrinth.PENDING_SUFFIX)
    assert (plugin_marker.read_text(encoding="utf-8") == plugin.name)
    assert modrinth.is_pending(plugin) and modrinth.is_pending(mod)
    assert plugin.exists() and mod.exists()  # the jars are untouched until flush
    assert [item.file_name for item in modrinth.installed(server, "plugin")] == []
    assert [item.file_name for item in modrinth.installed(server, "mod")] == []

    removed = modrinth.flush_uninstalls(server)
    assert set(removed) == {plugin, mod, ghost}  # missing jars are tolerated
    assert not any(marker.exists() for marker in (plugin_marker, mod_marker, ghost_marker))
    assert not plugin.exists() and not mod.exists()
    assert not modrinth.is_pending(plugin)
    assert modrinth.flush_uninstalls(server) == []


def test_reinstalling_cancels_a_queued_uninstall(monkeypatch, tmp_path):
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.PAPER),
                             server_dir=tmp_path)
    content = b"plugin jar"
    addon = modrinth.AddonVersion(
        id="v1", name="Addon", version_number="1.0", game_version="1.21.4",
        loader="paper", file_name="addon.jar", download_url="https://cdn.test/addon.jar",
        sha512=hashlib.sha512(content).hexdigest(),
    )

    def fake_download(url, destination, *, timeout):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination

    monkeypatch.setattr(modrinth, "download_file", fake_download)
    path = modrinth.install(server, addon)
    marker = modrinth.queue_uninstall(server, path)
    assert marker.exists() and modrinth.is_pending(path)

    assert modrinth.install(server, addon) == path
    assert not marker.exists() and not modrinth.is_pending(path)
    assert path.read_bytes() == content
    assert [item.file_name for item in modrinth.installed(server)] == ["addon.jar"]


def _fake_download(content: bytes):
    def fake_download(_url, destination, *, timeout):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return destination
    return fake_download


def _addon(content: bytes) -> modrinth.AddonVersion:
    return modrinth.AddonVersion(
        id="v1", name="Addon", version_number="1.0", game_version="1.21.4",
        loader="paper", file_name="addon.jar", download_url="https://cdn.test/addon.jar",
        sha512=hashlib.sha512(content).hexdigest(),
    )


def test_running_install_is_verified_then_applied_on_flush(monkeypatch, tmp_path):
    """A running server gets a staged, hash-checked file, not a WinError dialog."""
    content = b"verified plugin"
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.PAPER),
                             server_dir=tmp_path, is_active=True)
    monkeypatch.setattr(modrinth, "download_file", _fake_download(content))

    outcome = modrinth.install_addon(server, _addon(content))
    target = tmp_path / "plugins" / "addon.jar"
    stage = target.with_name(target.name + modrinth.STAGE_SUFFIX)
    marker = target.with_name(target.name + modrinth.INSTALL_PENDING_SUFFIX)
    assert outcome == modrinth.InstallOutcome(target, deferred=True)
    assert not target.exists()  # nothing is copied over a running jar
    assert stage.read_bytes() == content  # downloaded and verified immediately
    assert marker.is_file()
    assert modrinth.is_install_pending(target)
    assert modrinth.pending_installs(server) == [target]
    assert modrinth.installed(server) == []

    server.is_active = False
    assert modrinth.flush_installs(server) == [target]
    assert target.read_bytes() == content
    assert not stage.exists() and not marker.exists()
    assert [item.file_name for item in modrinth.installed(server)] == ["addon.jar"]
    assert modrinth.flush_installs(server) == []


def test_locked_jar_is_deferred_instead_of_raising_permission_error(monkeypatch, tmp_path):
    content = b"new plugin jar"
    server = SimpleNamespace(config=SimpleNamespace(server_type=ServerType.PAPER),
                             server_dir=tmp_path, is_active=False)
    target = tmp_path / "plugins" / "addon.jar"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old plugin jar")
    monkeypatch.setattr(modrinth, "download_file", _fake_download(content))
    real_replace = modrinth.os.replace

    def locked_replace(source, destination):
        if destination == target:
            raise PermissionError(13, "Access is denied")  # errno.EACCES
        return real_replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(modrinth.os, "replace", locked_replace)
        outcome = modrinth.install_addon(server, _addon(content))

    assert outcome.deferred
    assert target.read_bytes() == b"old plugin jar"  # untouched while locked
    assert modrinth.pending_installs(server) == [target]
    assert modrinth.flush_installs(server) == [target]
    assert target.read_bytes() == content

