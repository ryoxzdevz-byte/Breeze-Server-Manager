"""Import a local mod/plugin file and install what it needs to run.

The chosen jar is copied into ``mods/`` or ``plugins/``. Breeze then reads its
loader metadata (Fabric, Quilt, Forge, NeoForge, Bukkit, Paper, Bungee,
Velocity), identifies the project on **both** Modrinth and CurseForge, and
installs the required dependencies from whichever catalog has a compatible
file.

Identification is best effort and never blocks the import: a jar that cannot
be found online is still added, and the result reports what could not be
resolved.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from breeze_core import MinecraftServer
from breeze_core.exceptions import DownloadError

from breeze.core import curseforge, modrinth

MAX_DEPTH = 6
JAR_SUFFIXES = {".jar", ".zip"}

# Loader/runtime pseudo-mod ids. They are requirements of the platform, not
# projects the catalogs can download.
PSEUDO_MODS = frozenset({
    "bukkit", "fabric", "fabric-loader", "fabricloader", "forge", "java",
    "javafml", "loader", "lowcodefml", "mcloader", "minecraft", "neoforge",
    "paper", "purpur", "quilt", "quilt-loader", "quilt_loader", "quiltloader",
    "spigot",
})

# Version/loader noise in file names ("appleskin-forge-mc1.21-2.5.1.jar").
_GENERIC_TOKENS = frozenset({
    "api", "bukkit", "client", "common", "fabric", "forge", "jar", "lib",
    "library", "mod", "mods", "neoforge", "paper", "plugin", "plugins",
    "quilt", "server", "spigot", "universal", "velocity", "zip",
})
_VERSION_TOKEN = re.compile(r"^(?:mc|v)?\d")
_BRACKETS = re.compile(r"[\[(].*?[\])]")


@dataclass(frozen=True)
class JarInfo:
    """What Breeze can read directly from a local jar/zip."""

    path: Path
    file_name: str
    sha1: str
    sha512: str
    fingerprint: int
    kind: str
    ids: tuple[str, ...]
    name: str
    version: str
    loaders: frozenset[str]
    required: tuple[str, ...]
    optional: tuple[str, ...]


@dataclass(frozen=True)
class CatalogMatch:
    """A project/file found in one of the catalogs."""

    source: str
    project_id: str
    title: str
    version: modrinth.AddonVersion
    kind: str


@dataclass(frozen=True)
class DependencyStatus:
    """What happened to one dependency of the imported file."""

    name: str
    status: str  # installed / already / missing / optional
    source: str = ""
    file_name: str = ""
    detail: str = ""


@dataclass(frozen=True)
class ImportResult:
    """Summary shown after importing a local file."""

    file_name: str
    title: str
    version: str
    source: str
    kind: str
    path: Path
    deferred: bool = False
    identified: bool = False
    warning: str = ""
    dependencies: tuple[DependencyStatus, ...] = ()


@dataclass
class _Context:
    server: MinecraftServer
    kind: str
    installed_pids: set[str]
    installed_files: set[str]
    visited: set[str]
    installed: list[DependencyStatus] = field(default_factory=list)
    already: list[DependencyStatus] = field(default_factory=list)
    missing: list[DependencyStatus] = field(default_factory=list)


# --------------------------------------------------------------- small helpers


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).casefold())


def _tokens(text: str) -> set[str]:
    words = {t for t in re.split(r"[^a-z0-9]+", str(text).casefold()) if len(t) >= 3}
    return {t for t in words - _GENERIC_TOKENS if not _VERSION_TOKEN.match(t)}


def _filename_words(file_name: str) -> str:
    """Readable project name from a jar name, dropping version/loader noise."""
    stem = _BRACKETS.sub(" ", Path(file_name).stem)
    parts = [part for part in re.split(r"[-_.+ ]+", stem) if part]
    keep = []
    for part in parts:
        low = part.casefold()
        if low in _GENERIC_TOKENS or _VERSION_TOKEN.match(low):
            continue
        keep.append(part)
    return " ".join(keep) or Path(file_name).stem


def _digest(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _murmur2(data: bytes, seed: int = 1) -> int:
    """CurseForge's 32-bit MurmurHash2 fingerprint (seed 1)."""
    length = len(data)
    m = 0x5BD1E995
    h = (seed ^ length) & 0xFFFFFFFF
    end = length & ~3
    index = 0
    while index < end:
        k = (data[index] | (data[index + 1] << 8)
             | (data[index + 2] << 16) | (data[index + 3] << 24))
        k = (k * m) & 0xFFFFFFFF
        k ^= k >> 24
        k = (k * m) & 0xFFFFFFFF
        h = (h * m) & 0xFFFFFFFF
        h ^= k
        index += 4
    remaining = length & 3
    if remaining == 3:
        h ^= data[index + 2] << 16
    if remaining >= 2:
        h ^= data[index + 1] << 8
    if remaining >= 1:
        h ^= data[index]
        h = (h * m) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * m) & 0xFFFFFFFF
    h ^= h >> 15
    return h & 0xFFFFFFFF


def _fingerprint(path: Path) -> int:
    return _murmur2(path.read_bytes())


def _is_pseudo(name: str) -> bool:
    return name.casefold().replace("_", "-") in PSEUDO_MODS


def _dedupe(values) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    if isinstance(values, str):
        values = [values]
    for value in values:
        name = str(value or "").strip()
        key = name.casefold()
        if not name or key in seen or _is_pseudo(name):
            continue
        seen.add(key)
        result.append(name)
    return tuple(result)


# ---------------------------------------------------------------- jar metadata


def _json_member(zf: zipfile.ZipFile, name: str) -> dict:
    try:
        payload = json.loads(zf.read(name).decode("utf-8-sig"))
    except (KeyError, UnicodeDecodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _yaml_member(zf: zipfile.ZipFile, name: str) -> dict:
    try:
        payload = yaml.safe_load(zf.read(name).decode("utf-8-sig"))
    except (KeyError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _fabric_metadata(zf: zipfile.ZipFile):
    data = _json_member(zf, "fabric.mod.json")
    if not data:
        return None
    ids = _dedupe([data.get("id")])
    name = str(data.get("name") or (ids[0] if ids else ""))
    version = str(data.get("version") or "")
    depends = data.get("depends") if isinstance(data.get("depends"), dict) else {}
    recommends = data.get("recommends") if isinstance(data.get("recommends"), dict) else {}
    suggests = data.get("suggests") if isinstance(data.get("suggests"), dict) else {}
    return ids, name, version, {"fabric"}, _dedupe(depends), _dedupe(
        list(recommends) + list(suggests)), "mod"


def _quilt_metadata(zf: zipfile.ZipFile):
    data = _json_member(zf, "quilt.mod.json")
    loader = data.get("quilt_loader") if isinstance(data.get("quilt_loader"), dict) else {}
    if not loader:
        return None
    meta = loader.get("metadata") if isinstance(loader.get("metadata"), dict) else {}
    ids = _dedupe([loader.get("id")])
    name = str(meta.get("name") or (ids[0] if ids else ""))
    version = str(loader.get("version") or "")
    required: list[str] = []
    optional: list[str] = []
    depends = loader.get("depends")
    if isinstance(depends, list):
        for entry in depends:
            if not isinstance(entry, dict):
                continue
            dep_id = str(entry.get("id") or "")
            if not dep_id or _is_pseudo(dep_id):
                continue
            (optional if entry.get("optional") else required).append(dep_id)
    elif isinstance(depends, dict):
        required.extend(str(key) for key in depends)
    return ids, name, version, {"quilt"}, _dedupe(required), _dedupe(optional), "mod"


def _forge_metadata(zf: zipfile.ZipFile, member: str, loader: str):
    try:
        data = tomllib.loads(zf.read(member).decode("utf-8-sig"))
    except (KeyError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    mods = data.get("mods") if isinstance(data.get("mods"), list) else []
    ids = _dedupe([entry.get("modId") for entry in mods if isinstance(entry, dict)])
    main = next((entry for entry in mods if isinstance(entry, dict)), {})
    name = str(main.get("displayName") or (ids[0] if ids else ""))
    version = str(main.get("version") or "")
    required: list[str] = []
    optional: list[str] = []
    dependencies = data.get("dependencies")
    if isinstance(dependencies, dict):
        for entries in dependencies.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                dep_id = str(entry.get("modId") or "")
                if not dep_id or _is_pseudo(dep_id):
                    continue
                dep_type = str(entry.get("type") or "").casefold()
                if dep_type in {"incompatible", "discouraged"}:
                    continue
                if entry.get("mandatory", True) is False or dep_type in {"optional", "recommended"}:
                    optional.append(dep_id)
                else:
                    required.append(dep_id)
    return ids, name, version, {loader}, _dedupe(required), _dedupe(optional), "mod"


def _bukkit_metadata(zf: zipfile.ZipFile, member: str):
    data = _yaml_member(zf, member)
    if not data:
        return None
    name = str(data.get("name") or "")
    ids = _dedupe([name])
    version = str(data.get("version") or "")
    required = list(_dedupe(data.get("depend") or []))
    optional = list(_dedupe(data.get("softdepend") or data.get("softdepends") or []))
    loaders = {"paper"} if member == "paper-plugin.yml" else {"bukkit"}
    if member == "paper-plugin.yml":
        dependencies = data.get("dependencies")
        if isinstance(dependencies, dict):
            for group in dependencies.values():
                if not isinstance(group, dict):
                    continue
                for plugin_name, options in group.items():
                    if not isinstance(options, dict):
                        continue
                    target = optional if options.get("required") is False else required
                    target.append(str(plugin_name))
    return ids, name, version, loaders, _dedupe(required), _dedupe(optional), "plugin"


def _velocity_metadata(zf: zipfile.ZipFile):
    data = _json_member(zf, "velocity-plugin.json") or _json_member(
        zf, "META-INF/velocity-plugin.json")
    if not data:
        return None
    ids = _dedupe([data.get("id")])
    name = str(data.get("name") or (ids[0] if ids else ""))
    version = str(data.get("version") or "")
    required: list[str] = []
    optional: list[str] = []
    for entry in data.get("dependencies") or []:
        if not isinstance(entry, dict):
            continue
        dep_id = str(entry.get("id") or "")
        if not dep_id or _is_pseudo(dep_id):
            continue
        (optional if entry.get("optional") else required).append(dep_id)
    return ids, name, version, {"velocity"}, _dedupe(required), _dedupe(optional), "plugin"


def _metadata(path: Path):
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        if "fabric.mod.json" in names:
            return _fabric_metadata(zf)
        if "quilt.mod.json" in names:
            return _quilt_metadata(zf)
        if "META-INF/neoforge.mods.toml" in names:
            return _forge_metadata(zf, "META-INF/neoforge.mods.toml", "neoforge")
        if "META-INF/mods.toml" in names:
            return _forge_metadata(zf, "META-INF/mods.toml", "forge")
        for member in ("paper-plugin.yml", "plugin.yml", "bungee.yml"):
            if member in names:
                return _bukkit_metadata(zf, member)
        return _velocity_metadata(zf)


def read_jar(path: Path | str) -> JarInfo:
    """Read hashes and loader metadata from a local mod/plugin file."""
    path = Path(path)
    if path.suffix.casefold() not in JAR_SUFFIXES:
        raise ValueError(f"{path.name} isn't a .jar or .zip mod/plugin")
    if not path.is_file():
        raise FileNotFoundError(path)
    try:
        metadata = _metadata(path)
    except (OSError, zipfile.BadZipFile) as error:
        raise ValueError(f"Can't read {path.name}: {error}") from error

    fallback_name = _filename_words(path.name)
    if metadata is None:
        ids, name, version, loaders, required, optional, kind = (
            (), fallback_name, "", frozenset(), (), (), "")
    else:
        ids, name, version, loaders, required, optional, kind = metadata
        name = name or fallback_name

    return JarInfo(
        path=path,
        file_name=path.name,
        sha1=_digest(path, "sha1"),
        sha512=_digest(path, "sha512"),
        fingerprint=_fingerprint(path),
        kind=kind,
        ids=ids,
        name=name,
        version=version,
        loaders=frozenset(loaders),
        required=required,
        optional=optional,
    )


# ------------------------------------------------------------------ catalogs


def _match_score(ids, name: str, file_name: str, result: modrinth.AddonResult) -> int:
    """How strongly a local jar looks like a catalog result (0 = no match)."""
    slug = str(getattr(result, "slug", "") or "")
    result_names = {_normal(result.title), _normal(slug)}
    result_names.discard("")
    result_tokens = _tokens(result.title) | _tokens(slug)
    best = 0

    for ident in ids:
        norm = _normal(ident)
        if not norm:
            continue
        if norm in result_names:
            return 100
        if len(norm) >= 4 and norm in result_tokens:
            best = max(best, 80)
        elif len(norm) >= 8 and any(norm in candidate for candidate in result_names):
            best = max(best, 60)

    query_tokens = _tokens(name) | _tokens(_filename_words(file_name))
    if query_tokens:
        if query_tokens == result_tokens:
            best = max(best, 90)
        elif query_tokens <= result_tokens:
            best = max(best, 75)
        elif len(result_tokens) >= 2 and result_tokens <= query_tokens:
            best = max(best, 50)
        else:
            overlap = len(query_tokens & result_tokens)
            if overlap and overlap >= max(1, len(query_tokens) - 1):
                best = max(best, 30)
    elif _normal(name) and _normal(name) in result_names:
        best = max(best, 90)
    return best


def _best_version(versions: list[modrinth.AddonVersion], *, version_id: str = "",
                  file_name: str = "", sha1: str = "", sha512: str = ""
                  ) -> modrinth.AddonVersion:
    """Prefer the exact file the jar came from, then the newest compatible one."""
    if version_id:
        for version in versions:
            if version.id == version_id:
                return version
    if sha512:
        for version in versions:
            if version.sha512 and version.sha512.casefold() == sha512.casefold():
                return version
    if sha1:
        for version in versions:
            if version.sha1 and version.sha1.casefold() == sha1.casefold():
                return version
    if file_name:
        for version in versions:
            if version.file_name.casefold() == file_name.casefold():
                return version
    return versions[0]


def _search_catalog(name: str, server: MinecraftServer, kind: str, *,
                    ids=(), file_name: str = "", version_id: str = "",
                    sha1: str = "", sha512: str = "", timeout: float = 10
                    ) -> CatalogMatch | None:
    """Search Modrinth and CurseForge, then keep the strongest name match."""
    query = name or _filename_words(file_name)
    if not query:
        return None
    candidates = []
    for source, backend in (("modrinth", modrinth), ("curseforge", curseforge)):
        try:
            results = backend.search(
                query, server.config.server_type, server.version,
                limit=10, timeout=timeout, kind=kind)
        except Exception:  # pylint: disable=broad-exception-caught
            continue
        for result in results:
            score = _match_score(ids, query, file_name, result)
            if score:
                candidates.append((score, source, result))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1] == "modrinth"), reverse=True)
    _, source, result = candidates[0]
    backend = curseforge if source == "curseforge" else modrinth
    versions = list(result.compatible_versions)
    if not versions:
        try:
            versions = backend.versions(
                result.id, server.config.server_type, server.version,
                kind=kind, timeout=timeout)
        except Exception:  # pylint: disable=broad-exception-caught
            versions = []
    if not versions:
        return None
    chosen = _best_version(versions, version_id=version_id, file_name=file_name,
                           sha1=sha1, sha512=sha512)
    return CatalogMatch(source, result.id, result.title, chosen, kind)


def _modrinth_exact(info: JarInfo, kind: str) -> CatalogMatch | None:
    for algorithm, digest in (("sha512", info.sha512), ("sha1", info.sha1)):
        version = modrinth.version_by_hash(digest, algorithm, kind=kind, timeout=10)
        if version is None or not version.project_id:
            continue
        details = modrinth.project(version.project_id, timeout=10) or {}
        title = str(details.get("title") or info.name or version.name)
        return CatalogMatch("modrinth", version.project_id, title,
                            replace(version, project_title=title), kind)
    return None


def _curseforge_exact(info: JarInfo, kind: str) -> CatalogMatch | None:
    try:
        found = curseforge.version_by_fingerprint(
            info.fingerprint, kind=kind, timeout=10)
    except DownloadError:
        return None
    if found is None:
        return None
    project_id, version = found
    details = curseforge.project(project_id, timeout=10) or {}
    title = str(details.get("name") or info.name or version.name)
    return CatalogMatch("curseforge", project_id, title,
                        replace(version, project_title=title), kind)


def identify(info: JarInfo, server: MinecraftServer, kind: str) -> CatalogMatch | None:
    """Identify a local file: exact hash/fingerprint first, then a name search."""
    exact = _modrinth_exact(info, kind)
    if exact is not None:
        return exact
    exact = _curseforge_exact(info, kind)
    if exact is not None:
        return exact
    return _search_catalog(
        info.name or _filename_words(info.file_name), server, kind,
        ids=info.ids + (info.name,), file_name=info.file_name,
        sha1=info.sha1, sha512=info.sha512)


# ------------------------------------------------------------- dependencies


def _resolve_kind(info: JarInfo, server: MinecraftServer,
                  preferred: str | None) -> str:
    available = modrinth.available_kinds(server.config.server_type)
    if not available:
        return ""
    if info.kind in available:
        return info.kind
    if preferred in available:
        return str(preferred)
    return available[0]


def _compatibility_warning(info: JarInfo, server: MinecraftServer, kind: str) -> str:
    if kind != "mod" or not info.loaders:
        return ""
    allowed = set(modrinth.loaders_for(server.config.server_type, "mod"))
    hints = set(info.loaders)
    if hints & allowed:
        return ""
    # Quilt runs Fabric mods, and Fabric API is used by Quilt packs.
    if hints & {"quilt", "fabric"} and allowed & {"quilt", "fabric"}:
        return ""
    return (f"This file is built for {', '.join(sorted(hints))} but this server "
            f"loads {', '.join(sorted(allowed))}. It may not start.")


def _context_from_server(server: MinecraftServer, kind: str) -> _Context:
    installed_pids: set[str] = set()
    installed_files: set[str] = set()
    for addon_kind in ("plugin", "mod"):
        for addon in modrinth.installed(server, addon_kind):
            installed_files.add(addon.file_name.casefold())
            meta = modrinth.read_meta(addon)
            project_id = str(meta.get("project_id") or "")
            if project_id:
                installed_pids.add(project_id)
    return _Context(server, kind, installed_pids, installed_files, set())


def _dep_keys(dep: modrinth.AddonDependency) -> set[str]:
    keys = set()
    for value in (dep.project_id, dep.name, Path(dep.name).stem if dep.name else ""):
        norm = _normal(value)
        if norm:
            keys.add(norm)
    return keys


def _already_installed(match: CatalogMatch, ctx: _Context) -> bool:
    if match.project_id and match.project_id in ctx.installed_pids:
        return True
    return match.version.file_name.casefold() in ctx.installed_files


def _download_title(match: CatalogMatch) -> str:
    return match.title or match.version.project_title or match.version.name


def _dependency_present(dep: modrinth.AddonDependency, ctx: _Context) -> bool:
    """Whether a dependency is already on disk, before asking a catalog."""
    if dep.project_id and dep.project_id in ctx.installed_pids:
        return True
    name = _normal(dep.name)
    if len(name) < 4 or _is_pseudo(dep.name):
        return False
    for file_name in ctx.installed_files:
        normalized = _normal(file_name)
        if name in normalized or normalized in name:
            return True
    return False


def _match_for_dependency(dep: modrinth.AddonDependency,
                          ctx: _Context) -> CatalogMatch | None:
    """Resolve one dependency id/name to a compatible catalog file."""
    backends = (("curseforge", curseforge), ("modrinth", modrinth))
    if dep.source == "modrinth":
        backends = (("modrinth", modrinth), ("curseforge", curseforge))
    if dep.project_id:
        for source, backend in backends:
            try:
                versions = backend.versions(
                    dep.project_id, ctx.server.config.server_type,
                    ctx.server.version, kind=ctx.kind, timeout=10)
            except Exception:  # pylint: disable=broad-exception-caught
                versions = []
            if not versions:
                continue
            chosen = _best_version(versions, version_id=dep.version_id,
                                   file_name=dep.name)
            details = backend.project(dep.project_id, timeout=10) or {}
            title = str(details.get("title") or details.get("name")
                        or dep.name or chosen.name)
            chosen = replace(chosen, project_title=title)
            return CatalogMatch(source, dep.project_id, title, chosen, ctx.kind)
    return _search_catalog(
        dep.name, ctx.server, ctx.kind, ids=(dep.project_id, dep.name),
        file_name=dep.name if Path(dep.name).suffix else "",
        version_id=dep.version_id, timeout=10)


def _resolve_dependency(dep: modrinth.AddonDependency, ctx: _Context,
                        depth: int = 0) -> None:
    """Install one required dependency and, recursively, its own requirements."""
    keys = _dep_keys(dep)
    if depth > MAX_DEPTH:
        ctx.missing.append(DependencyStatus(dep.name, "missing",
                                            detail="Dependency chain is too deep"))
        return
    if keys & ctx.visited:
        return
    ctx.visited.update(keys)

    if _dependency_present(dep, ctx):
        ctx.already.append(DependencyStatus(dep.name, "already"))
        return

    match = _match_for_dependency(dep, ctx)
    if match is None:
        ctx.missing.append(DependencyStatus(dep.name, "missing",
                                            detail="Not found on Modrinth or CurseForge"))
        return

    # Titles/filenames also identify the dependency, so the metadata name from
    # the jar does not resolve the same project a second time.
    ctx.visited.add(_normal(match.title))
    ctx.visited.add(_normal(match.version.file_name))

    if _already_installed(match, ctx):
        ctx.already.append(DependencyStatus(
            _download_title(match), "already", match.source,
            match.version.file_name))
        return

    for child in match.version.dependencies:
        if child.required:
            _resolve_dependency(child, ctx, depth + 1)

    # A file copied in by hand may already be there without a sidecar.
    if match.version.file_name.casefold() in ctx.installed_files:
        ctx.already.append(DependencyStatus(
            _download_title(match), "already", match.source,
            match.version.file_name))
        return

    version = replace(match.version, project_title=_download_title(match),
                      kind=ctx.kind, source=match.source)
    try:
        path = modrinth.install(ctx.server, version)
    except Exception as error:  # pylint: disable=broad-exception-caught
        ctx.missing.append(DependencyStatus(
            _download_title(match), "missing", match.source,
            match.version.file_name, str(error)))
        return
    ctx.installed_files.add(Path(path).name.casefold())
    ctx.installed.append(DependencyStatus(
        _download_title(match), "installed", match.source, Path(path).name))


# ------------------------------------------------------------------- import


def import_from_file(server: MinecraftServer, source: Path | str,
                     *, kind: str | None = None) -> ImportResult:
    """Copy a local mod/plugin into the server and install its requirements.

    ``kind`` is only a preference (the Mods or Plugins page the user clicked);
    the jar manifest decides when it can, so a plugin imported from the Mods
    page still lands in ``plugins/``.
    """
    info = read_jar(source)
    resolved_kind = _resolve_kind(info, server, kind)
    if not resolved_kind:
        raise ValueError("This server can't load mods or plugins")

    outcome = modrinth.import_file(server, info.path, resolved_kind)
    match = identify(info, server, resolved_kind)
    warning = _compatibility_warning(info, server, resolved_kind)

    title = match.title if match is not None else info.name
    version_number = (match.version.version_number if match is not None
                      else info.version)
    source_name = match.source if match is not None else "local"
    meta = {
        "project_id": match.project_id if match is not None else "",
        "project_title": title,
        "version_id": match.version.id if match is not None else "",
        "version_number": version_number,
        "file_name": outcome.path.name,
        "kind": resolved_kind,
        "source": source_name,
    }
    modrinth.write_meta(outcome.path, meta)
    if outcome.deferred:
        # The jar is still staged: carry the project metadata in the marker so
        # the applied file keeps its title/version on the Installed page.
        marker = outcome.path.with_name(
            outcome.path.name + modrinth.INSTALL_PENDING_SUFFIX)
        try:
            pending = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pending = {}
        if isinstance(pending, dict):
            pending.update(meta)
            marker.write_text(json.dumps(pending), encoding="utf-8")

    ctx = _context_from_server(server, resolved_kind)
    ctx.installed_files.add(outcome.path.name.casefold())
    if meta["project_id"]:
        ctx.installed_pids.add(str(meta["project_id"]))
    ctx.visited.update(_normal(value) for value in
                       (info.ids + (info.name, title)) if _normal(value))

    optional_names: list[str] = list(info.optional)
    if match is not None:
        for dep in match.version.dependencies:
            if dep.required:
                _resolve_dependency(dep, ctx, 0)
            elif dep.name:
                optional_names.append(dep.name)
    # The jar's own manifest may know plugin/mod ids that the catalog file does
    # not list (or there was no catalog match at all).
    for dep_name in info.required:
        _resolve_dependency(modrinth.AddonDependency(name=dep_name), ctx, 0)

    dependencies = list(ctx.installed) + list(ctx.already)
    seen_optional: set[str] = set()
    for name in optional_names:
        key = name.casefold()
        if key not in seen_optional and not _is_pseudo(name):
            seen_optional.add(key)
            dependencies.append(DependencyStatus(name, "optional"))
    dependencies += list(ctx.missing)
    return ImportResult(
        file_name=info.file_name,
        title=title,
        version=str(version_number),
        source=source_name,
        kind=resolved_kind,
        path=outcome.path,
        deferred=outcome.deferred,
        identified=match is not None,
        warning=warning,
        dependencies=tuple(dependencies),
    )


__all__ = [
    "DependencyStatus", "ImportResult", "JarInfo", "import_from_file", "read_jar",
]
