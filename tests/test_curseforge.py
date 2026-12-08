"""CurseForge catalog through the public api.curse.tools mirror."""

from breeze_core import ServerType

from breeze.core import curseforge


def test_search_maps_results_and_uses_loader_and_game_version(monkeypatch):
    calls = []

    def fake_get_json(endpoint, params=None, *, timeout):
        calls.append((endpoint, params, timeout))
        assert endpoint == "mods/search"
        return {"data": [{
            "id": 388172,
            "name": "GeckoLib",
            "slug": "geckolib",
            "summary": "Animation engine",
            "downloadCount": 438605020,
            "logo": {"thumbnailUrl": "https://media.test/gecko.png"},
            "screenshots": [{"thumbnailUrl": "https://media.test/shot.png"}],
        }]}

    monkeypatch.setattr(curseforge, "_get_json", fake_get_json)
    results = curseforge.search("gecko", ServerType.FORGE, "1.20.1-47.3.0")

    assert [result.title for result in results] == ["GeckoLib"]
    result = results[0]
    assert (result.id, result.slug, result.source, result.kind) == (
        "388172", "geckolib", "curseforge", "mod")
    assert result.icon_url == "https://media.test/gecko.png"
    assert result.image_url == "https://media.test/shot.png"

    params = calls[0][1]
    assert params["gameId"] == 432
    assert params["classId"] == 6
    assert params["gameVersion"] == "1.20.1"
    assert params["modLoaderType"] == 1  # Forge


def test_plugin_search_uses_bukkit_class_and_no_mod_loader(monkeypatch):
    calls = []

    def fake_get_json(endpoint, params=None, *, timeout):
        calls.append(params)
        return {"data": [{"id": 31043, "name": "WorldEdit", "summary": "Edit"}]}

    monkeypatch.setattr(curseforge, "_get_json", fake_get_json)
    results = curseforge.search("world", ServerType.PAPER, "1.21.4", kind="plugin")

    assert results[0].kind == "plugin"
    assert calls[0]["classId"] == 5
    assert "modLoaderType" not in calls[0]


def test_search_rejects_a_kind_the_server_cannot_load(monkeypatch):
    monkeypatch.setattr(curseforge, "_get_json",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError))
    assert curseforge.search("x", ServerType.PAPER, "1.21.4", kind="mod") == []
    assert curseforge.versions("1", ServerType.PAPER, "1.21.4", kind="mod") == []


def test_versions_filter_files_and_expose_sha1(monkeypatch):
    def fake_get_json(endpoint, params=None, *, timeout):
        assert endpoint == "mods/388172/files"
        assert params["gameVersion"] == "1.20.1"
        assert params["modLoaderType"] == 1
        return {"data": [{
            "id": 9842853,
            "displayName": "geckolib-forge-1.20.1-4.8.6.jar",
            "fileName": "geckolib-forge-1.20.1-4.8.6.jar",
            "downloadUrl": "https://edge.test/geckolib.jar",
            "gameVersions": ["Client", "1.20.1", "Forge", "Server"],
            "hashes": [{"algo": 1, "value": "a" * 40}],
        }, {
            "id": 1,
            "displayName": "old",
            "fileName": "old.jar",
            "gameVersions": ["1.19.2", "Forge"],
        }]}

    monkeypatch.setattr(curseforge, "_get_json", fake_get_json)
    versions = curseforge.versions("388172", ServerType.FORGE, "1.20.1-47.3.0")

    assert len(versions) == 1
    version = versions[0]
    assert version.file_name == "geckolib-forge-1.20.1-4.8.6.jar"
    assert version.download_url == "https://edge.test/geckolib.jar"
    assert version.sha1 == "a" * 40
    assert version.source == "curseforge"
    assert "Forge" in version.loader
