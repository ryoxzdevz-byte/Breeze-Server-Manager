"""Importing a local mod/plugin: manifests, identification and dependencies."""

import hashlib
import json
import zipfile
from types import SimpleNamespace

import pytest

from breeze_core import ServerType
from breeze_core.exceptions import DownloadError

from breeze.core import addon_import, curseforge, modrinth


def _jar(tmp_path, name="addon.jar", files=None):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as zf:
        for member, content in (files or {}).items():
            zf.writestr(member, content if isinstance(content, str) else json.dumps(content))
    return path


def _server(tmp_path, server_type=ServerType.FABRIC, version="1.21", active=False):
    return SimpleNamespace(
        config=SimpleNamespace(server_type=server_type),
        version=version,
        server_dir=tmp_path / "server",
        is_active=active,
    )


def _fabric_jar(tmp_path, name="CoolMod-fabric-1.21-2.0.jar", depends=None):
    return _jar(tmp_path, name, {"fabric.mod.json": {
        "id": "coolmod",
        "name": "Cool Mod",
        "version": "2.0",
        "depends": depends or {"fabricloader": "*", "minecraft": "*", "java": ">=21"},
    }})


def test_read_jar_reads_fabric_manifest_hashes_and_dependencies(tmp_path):
    jar = _jar(tmp_path, "CoolMod-fabric-1.21-2.0.jar", {"fabric.mod.json": {
        "id": "coolmod",
        "name": "Cool Mod",
        "version": "2.0",
        "depends": {"fabricloader": "*", "minecraft": "*", "fabric-api": "*",
                    "java": ">=21"},
        "recommends": {"sodium": "*"},
    }})

    info = addon_import.read_jar(jar)

    content = jar.read_bytes()
    assert info.ids == ("coolmod",)
    assert (info.name, info.version, info.kind) == ("Cool Mod", "2.0", "mod")
    assert info.loaders == frozenset({"fabric"})
    assert info.required == ("fabric-api",)  # loader/minecraft/java are pseudo-mods
    assert info.optional == ("sodium",)
    assert info.sha1 == hashlib.sha1(content).hexdigest()
    assert info.sha512 == hashlib.sha512(content).hexdigest()
    assert info.fingerprint == addon_import._murmur2(content)


def test_read_jar_reads_forge_and_neoforge_manifests(tmp_path):
    forge = _jar(tmp_path, "example-forge.jar", {"META-INF/mods.toml": """
modLoader="javafml"
loaderVersion="[47,)"
[[mods]]
modId="examplemod"
displayName="Example Mod"
version="1.2.3"
[[dependencies.examplemod]]
modId="forge"
mandatory=true
[[dependencies.examplemod]]
modId="geckolib"
mandatory=true
[[dependencies.examplemod]]
modId="jei"
mandatory=false
"""})
    info = addon_import.read_jar(forge)
    assert info.ids == ("examplemod",)
    assert (info.name, info.kind) == ("Example Mod", "mod")
    assert info.loaders == frozenset({"forge"})
    assert info.required == ("geckolib",)
    assert info.optional == ("jei",)

    neo = _jar(tmp_path, "example-neo.jar", {"META-INF/neoforge.mods.toml": """
[[mods]]
modId="neomod"
displayName="Neo Mod"
version="3.0"
[[dependencies.neomod]]
modId="neoforge"
type="required"
[[dependencies.neomod]]
modId="cloth-config"
type="required"
"""})
    info = addon_import.read_jar(neo)
    assert info.loaders == frozenset({"neoforge"})
    assert info.required == ("cloth-config",)


def test_read_jar_reads_bukkit_paper_velocity_and_quilt_manifests(tmp_path):
    bukkit = _jar(tmp_path, "plugin.jar", {"plugin.yml": """
name: ExamplePlugin
version: 1.0
main: com.example.Plugin
depend: [Vault]
softdepend: [PlaceholderAPI]
"""})
    info = addon_import.read_jar(bukkit)
    assert (info.ids, info.kind) == (("ExamplePlugin",), "plugin")
    assert info.loaders == frozenset({"bukkit"})
    assert info.required == ("Vault",)
    assert info.optional == ("PlaceholderAPI",)

    # A single string (not a list) is still one dependency, not one per letter.
    single = _jar(tmp_path, "single-plugin.jar", {"plugin.yml": """
name: SinglePlugin
version: 1.0
depend: Vault
softdepend: PlaceholderAPI
"""})
    info = addon_import.read_jar(single)
    assert info.required == ("Vault",)
    assert info.optional == ("PlaceholderAPI",)

    paper = _jar(tmp_path, "paper.jar", {"paper-plugin.yml": {
        "name": "PaperPlugin",
        "version": "1.0",
        "dependencies": {"server": {
            "Vault": {"required": True, "load": "BEFORE"},
            "Optional": {"required": False},
        }},
    }})
    info = addon_import.read_jar(paper)
    assert info.loaders == frozenset({"paper"})
    assert info.required == ("Vault",)
    assert info.optional == ("Optional",)

    velocity = _jar(tmp_path, "velocity.jar", {"velocity-plugin.json": {
        "id": "velocityplugin",
        "name": "Velocity Plugin",
        "version": "1.0",
        "dependencies": [{"id": "luckperms", "optional": False},
                         {"id": "optional", "optional": True}],
    }})
    info = addon_import.read_jar(velocity)
    assert (info.kind, info.ids) == ("plugin", ("velocityplugin",))
    assert info.loaders == frozenset({"velocity"})
    assert info.required == ("luckperms",)
    assert info.optional == ("optional",)

    quilt = _jar(tmp_path, "quilt.jar", {"quilt.mod.json": {"quilt_loader": {
        "id": "quiltmod",
        "version": "1.0",
        "metadata": {"name": "Quilt Mod"},
        "depends": [{"id": "quilted", "optional": False},
                    {"id": "optional", "optional": True}],
    }}})
    info = addon_import.read_jar(quilt)
    assert info.loaders == frozenset({"quilt"})
    assert info.required == ("quilted",)
    assert info.optional == ("optional",)


def test_read_jar_rejects_non_jars_and_broken_archives(tmp_path):
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't a .jar or .zip"):
        addon_import.read_jar(text)

    broken = tmp_path / "broken.jar"
    broken.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="Can't read"):
        addon_import.read_jar(broken)


def test_identify_prefers_an_exact_modrinth_hash(tmp_path, monkeypatch):
    jar = _fabric_jar(tmp_path)
    version = modrinth.AddonVersion(
        "v1", "Cool Mod 2.0", "2.0", "1.21", "fabric", jar.name, "https://cdn.test/x.jar",
        project_id="coolmod", kind="mod")
    hashes = []

    def by_hash(digest, algorithm="sha512", *, kind="", timeout=15):
        hashes.append(algorithm)
        return version if algorithm == "sha512" else None

    monkeypatch.setattr(modrinth, "version_by_hash", by_hash)
    monkeypatch.setattr(modrinth, "project",
                        lambda project_id, timeout=15: {"title": "Cool Mod"})

    match = addon_import.identify(addon_import.read_jar(jar), _server(tmp_path), "mod")

    assert hashes == ["sha512"]
    assert (match.source, match.project_id, match.title) == (
        "modrinth", "coolmod", "Cool Mod")


def test_curseforge_file_payload_exposes_required_dependencies(monkeypatch):
    payload = {"data": [{
        "id": 10,
        "fileName": "cf.jar",
        "gameVersions": ["1.21.4", "Fabric"],
        "dependencies": [
            {"modId": 238222, "relationType": 3},
            {"modId": 999, "relationType": 2},
        ],
    }]}
    monkeypatch.setattr(curseforge, "_get_json", lambda *a, **k: payload)

    [version] = curseforge.versions("1", ServerType.FABRIC, "1.21.4", kind="mod")

    assert version.dependencies == (modrinth.AddonDependency(
        name="238222", project_id="238222", required=True, source="curseforge"),)


def test_curseforge_unsupported_fingerprints_are_remembered(monkeypatch):
    calls = []

    def unsupported(*_args, **_kwargs):
        calls.append(1)
        raise DownloadError("404")

    monkeypatch.setattr(curseforge, "_post_json", unsupported)
    monkeypatch.setattr(curseforge, "_fingerprints_supported", None)

    assert curseforge.version_by_fingerprint(123) is None
    assert curseforge.version_by_fingerprint(456) is None
    assert len(calls) == 1


def _fake_downloads(payloads):
    def download(url, destination, *, timeout):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payloads[url])
        return destination
    return download


def _version(project_id, content, *, file_name, title, dependencies=(), source="modrinth"):
    return modrinth.AddonVersion(
        id=f"{project_id}-v1", name=f"{title} 1.0", version_number="1.0",
        game_version="1.21", loader="fabric", file_name=file_name,
        download_url=f"https://cdn.test/{file_name}",
        sha512=hashlib.sha512(content).hexdigest(), kind="mod",
        project_id=project_id, project_title=title, source=source,
        dependencies=tuple(dependencies))


def test_import_installs_required_dependencies_from_both_catalogs(tmp_path, monkeypatch):
    source = _fabric_jar(tmp_path, depends={"fabric-api": "*"})
    local_content = source.read_bytes()
    payloads = {f"https://cdn.test/{name}": name.encode()
                for name in ("fabric-api.jar", "architectury.jar", "jei.jar")}

    fabric = _version("fabric-api", payloads["https://cdn.test/fabric-api.jar"],
                      file_name="fabric-api.jar", title="Fabric API",
                      dependencies=(
                          modrinth.AddonDependency(
                              name="Architectury", project_id="architectury",
                              required=True, source="modrinth"),
                          # A cycle back to the imported project must stop.
                          modrinth.AddonDependency(
                              name="Cool Mod", project_id="coolmod",
                              required=True, source="modrinth"),
                      ))
    architectury = _version(
        "architectury", payloads["https://cdn.test/architectury.jar"],
        file_name="architectury.jar", title="Architectury API")
    jei = _version("238222", payloads["https://cdn.test/jei.jar"],
                   file_name="jei.jar", title="JEI", source="curseforge")
    root = _version(
        "coolmod", local_content, file_name=source.name, title="Cool Mod",
        dependencies=(
            modrinth.AddonDependency(
                name="Fabric API", project_id="fabric-api", required=True,
                source="modrinth"),
            modrinth.AddonDependency(
                name="JEI", project_id="238222", required=True,
                source="curseforge"),
            modrinth.AddonDependency(
                name="Optional Thing", project_id="optional", required=False,
                source="modrinth"),
        ))

    monkeypatch.setattr(modrinth, "version_by_hash", lambda *a, **k: None)
    monkeypatch.setattr(curseforge, "version_by_fingerprint", lambda *a, **k: None)
    monkeypatch.setattr(modrinth, "search", lambda query, *a, **k: (
        [modrinth.AddonResult("coolmod", "Cool Mod", "", kind="mod",
                              compatible_versions=(root,))]
        if "cool" in query.casefold() else []))
    monkeypatch.setattr(curseforge, "search", lambda *a, **k: [])
    monkeypatch.setattr(modrinth, "versions", lambda project_id, *a, **k: {
        "fabric-api": [fabric], "architectury": [architectury],
    }.get(project_id, []))
    monkeypatch.setattr(curseforge, "versions", lambda project_id, *a, **k: (
        [jei] if project_id == "238222" else []))
    monkeypatch.setattr(modrinth, "project", lambda project_id, timeout=15: {
        "fabric-api": {"title": "Fabric API"},
        "architectury": {"title": "Architectury API"},
    }.get(project_id))
    monkeypatch.setattr(curseforge, "project", lambda project_id, timeout=15: (
        {"name": "JEI"} if project_id == "238222" else None))
    monkeypatch.setattr(modrinth, "download_file", _fake_downloads(payloads))

    server = _server(tmp_path)
    result = addon_import.import_from_file(server, source, kind="mod")

    mods = server.server_dir / "mods"
    assert result.identified and result.source == "modrinth"
    assert (mods / source.name).read_bytes() == local_content
    for name in ("fabric-api.jar", "architectury.jar", "jei.jar"):
        assert (mods / name).read_bytes() == payloads[f"https://cdn.test/{name}"]
    installed = {dep.name for dep in result.dependencies if dep.status == "installed"}
    assert installed == {"Fabric API", "Architectury API", "JEI"}
    asserts = {dep.name: dep.status for dep in result.dependencies}
    assert asserts["Fabric API"] == "installed"
    assert asserts["JEI"] == "installed"
    assert not any(dep.status == "missing" for dep in result.dependencies)
    assert modrinth.read_meta(mods / source.name)["project_id"] == "coolmod"


def test_import_skips_installed_and_optional_and_reports_missing(tmp_path, monkeypatch):
    source = _fabric_jar(tmp_path)
    server = _server(tmp_path)
    mods = server.server_dir / "mods"
    mods.mkdir(parents=True)
    existing = mods / "fabric-api-0.1.jar"
    existing.write_bytes(b"old")
    modrinth.write_meta(existing, {"project_id": "fabric-api", "source": "modrinth"})

    root = _version(
        "coolmod", source.read_bytes(), file_name=source.name, title="Cool Mod",
        dependencies=(
            modrinth.AddonDependency(name="Fabric API", project_id="fabric-api",
                                     required=True, source="modrinth"),
            modrinth.AddonDependency(name="Ghost Mod", project_id="ghost",
                                     required=True, source="modrinth"),
            modrinth.AddonDependency(name="Optional Thing", project_id="optional",
                                     required=False, source="modrinth"),
        ))
    monkeypatch.setattr(modrinth, "version_by_hash", lambda *a, **k: None)
    monkeypatch.setattr(curseforge, "version_by_fingerprint", lambda *a, **k: None)
    monkeypatch.setattr(modrinth, "search", lambda query, *a, **k: (
        [modrinth.AddonResult("coolmod", "Cool Mod", "", kind="mod",
                              compatible_versions=(root,))]
        if "cool" in query.casefold() else []))
    monkeypatch.setattr(curseforge, "search", lambda *a, **k: [])
    monkeypatch.setattr(modrinth, "versions", lambda *a, **k: [])
    monkeypatch.setattr(modrinth, "project", lambda *a, **k: None)
    monkeypatch.setattr(modrinth, "install",
                        lambda *a, **k: pytest.fail("nothing should be downloaded"))

    result = addon_import.import_from_file(server, source, kind="mod")

    statuses = {dep.name: dep.status for dep in result.dependencies}
    assert statuses["Fabric API"] == "already"
    assert statuses["Ghost Mod"] == "missing"
    assert statuses["Optional Thing"] == "optional"
    assert not (mods / "fabric-api-1.0.jar").exists()


def test_import_while_running_stages_the_file_and_keeps_metadata(tmp_path, monkeypatch):
    source = _fabric_jar(tmp_path)
    server = _server(tmp_path, active=True)
    root = _version("coolmod", source.read_bytes(), file_name=source.name,
                    title="Cool Mod")
    monkeypatch.setattr(modrinth, "version_by_hash", lambda *a, **k: None)
    monkeypatch.setattr(curseforge, "version_by_fingerprint", lambda *a, **k: None)
    monkeypatch.setattr(modrinth, "search", lambda *a, **k: [
        modrinth.AddonResult("coolmod", "Cool Mod", "", kind="mod",
                             compatible_versions=(root,))])
    monkeypatch.setattr(curseforge, "search", lambda *a, **k: [])

    result = addon_import.import_from_file(server, source, kind="mod")

    target = server.server_dir / "mods" / source.name
    stage = target.with_name(target.name + modrinth.STAGE_SUFFIX)
    marker = target.with_name(target.name + modrinth.INSTALL_PENDING_SUFFIX)
    assert result.deferred and not target.exists()
    assert stage.read_bytes() == source.read_bytes()
    pending = json.loads(marker.read_text(encoding="utf-8"))
    assert pending["project_id"] == "coolmod"
    assert pending["project_title"] == "Cool Mod"
    assert pending["source"] == "modrinth"

    server.is_active = False
    assert modrinth.flush_installs(server) == [target]
    meta = modrinth.read_meta(target)
    assert (meta["project_id"], meta["project_title"]) == ("coolmod", "Cool Mod")


def test_import_refuses_a_server_that_loads_neither_kind(tmp_path):
    source = _jar(tmp_path, "plugin.jar", {"plugin.yml": "name: Example\nversion: '1'\n"})
    with pytest.raises(ValueError, match="can't load mods or plugins"):
        addon_import.import_from_file(_server(tmp_path, ServerType.VANILLA), source)


def test_plugin_imported_from_the_mods_page_lands_in_plugins(tmp_path, monkeypatch):
    source = _jar(tmp_path, "example-plugin.jar", {"plugin.yml": """
name: ExamplePlugin
version: 1.0
"""})
    server = _server(tmp_path, ServerType.MOHIST)
    monkeypatch.setattr(modrinth, "version_by_hash", lambda *a, **k: None)
    monkeypatch.setattr(curseforge, "version_by_fingerprint", lambda *a, **k: None)
    monkeypatch.setattr(modrinth, "search", lambda *a, **k: [])
    monkeypatch.setattr(curseforge, "search", lambda *a, **k: [])

    result = addon_import.import_from_file(server, source, kind="mod")

    assert result.kind == "plugin" and not result.identified
    assert (server.server_dir / "plugins" / source.name).is_file()
    assert not (server.server_dir / "mods" / source.name).exists()
