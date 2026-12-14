"""Build the Windows installer of Breeze.

    python installer/build_installer.py                 # build from this source tree
    python installer/build_installer.py --wheel X.whl   # use an already built wheel
    python installer/build_installer.py --no-compile    # prepare the files only

What it does:

1. downloads a private, relocatable Python (python-build-standalone, the same
   builds ``uv`` uses) and checks its SHA-256;
2. installs Breeze and its dependencies into it with pip;
3. replaces the icon resources and the version name of its
   ``python.exe``/``pythonw.exe`` so the taskbar shows Breeze instead of
   Python;
4. compiles ``installer/breeze.iss`` with Inno Setup (``ISCC.exe``).

The installer copies that Python into ``%LOCALAPPDATA%\\Programs`` and starts the
app with ``pythonw.exe -m breeze``. The in-app updater keeps working because
it runs ``python -m pip install --upgrade`` on the interpreter running the app,
and this Python has both pip and tkinter (the "embeddable" Python from
python.org has neither).

Windows only (the Python it bundles is a Windows build). Output:
``dist/installer/breeze-setup-<version>.exe``.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ICON = ROOT / "src" / "breeze" / "static" / "logo.ico"
BUILD_DIR = ROOT / "build" / "installer"
CACHE_DIR = BUILD_DIR / "cache"
STAGE_DIR = BUILD_DIR / "stage"
OUTPUT_DIR = ROOT / "dist" / "installer"
ISS_FILE = ROOT / "installer" / "breeze.iss"

# Pinned private Python. To update it pick a release at
# https://github.com/astral-sh/python-build-standalone/releases and copy the
# asset name and its sha256 (shown next to the asset on GitHub).
PYTHON_RELEASE = "20261026"
PYTHON_ASSET = "cpython-3.12.16+20261026-x86_64-pc-windows-msvc-install_only.tar.gz"
PYTHON_SHA256 = "590dfcbe3a34c07301e6332e13e2188b98655cd072b08afa45a7998dc4c22bc5"
PYTHON_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
              f"{PYTHON_RELEASE}/{PYTHON_ASSET.replace('+', '%2B')}")


def log(message: str) -> None:
    print(f"[installer] {message}", flush=True)


def run(command: list[str | Path], **kwargs) -> None:
    log("$ " + " ".join(str(part) for part in command))
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def project_version() -> str:
    with open(ROOT / "pyproject.toml", "rb") as handle:
        return tomllib.load(handle)["project"]["version"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_python() -> Path:
    """Download the pinned Python archive (cached) and verify it."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    archive = CACHE_DIR / PYTHON_ASSET
    if archive.exists() and sha256(archive) == PYTHON_SHA256:
        log(f"Using cached {archive.name}")
        return archive
    log(f"Downloading {PYTHON_URL}")
    partial = archive.with_suffix(".part")
    with urllib.request.urlopen(PYTHON_URL, timeout=120) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)
    actual = sha256(partial)
    if actual != PYTHON_SHA256:
        partial.unlink()
        raise SystemExit(f"Checksum mismatch for {PYTHON_ASSET}: got {actual}")
    partial.replace(archive)
    return archive


def extract_python(archive: Path) -> Path:
    """Extract the archive into a clean stage folder. Returns ``stage/python``."""
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    STAGE_DIR.mkdir(parents=True)
    log(f"Extracting {archive.name}")
    with tarfile.open(archive) as tar:
        tar.extractall(STAGE_DIR, filter="data")
    python_dir = STAGE_DIR / "python"
    for required in ("python.exe", "pythonw.exe"):
        if not (python_dir / required).exists():
            raise SystemExit(f"{required} is missing from {archive.name}")
    return python_dir


def build_wheel(python: Path) -> Path:
    """Build the wheel of this source tree with the bundled Python."""
    wheel_dir = BUILD_DIR / "wheel"
    if wheel_dir.exists():
        shutil.rmtree(wheel_dir)
    # setuptools reuses build/lib when it exists: without this, a source change
    # can silently end up missing from the wheel (and from the installer).
    for stale in (ROOT / "build" / "lib", ROOT / "build" / "bdist.win-amd64",
                  ROOT / "build" / "temp"):
        if stale.exists():
            shutil.rmtree(stale, ignore_errors=True)
    for info in (ROOT / "src").glob("*.egg-info"):
        shutil.rmtree(info, ignore_errors=True)
    run([python, "-m", "pip", "wheel", "--no-deps", "--disable-pip-version-check",
         "--wheel-dir", wheel_dir, ROOT])
    wheels = sorted(wheel_dir.glob("breeze-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"Expected one wheel in {wheel_dir}, found {len(wheels)}")
    return wheels[0]


def install_app(python: Path, wheel: Path) -> None:
    run([python, "-m", "pip", "install", "--disable-pip-version-check",
         "--no-warn-script-location", "--no-cache-dir", wheel])
    # Smoke test: the package and its Qt bindings import in the bundled Python
    run([python, "-I", "-c",
         "import breeze, breeze_core, PySide6.QtWidgets, tkinter; print('imports ok')"])


# ------------------------------------------------------------------ icons
#
# Windows takes the taskbar icon of ``pythonw.exe -m breeze`` from the
# executable itself, not from the Qt window. The bundled Python ships its own
# icon, so the installer rewrites the RT_ICON/RT_GROUP_ICON resources of
# python.exe and pythonw.exe with Breeze's .ico before packaging them.
RT_ICON = 3
RT_GROUP_ICON = 14
LOAD_LIBRARY_AS_DATAFILE = 0x2
LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x20


def _win32_libs():
    if sys.platform != "win32":
        raise SystemExit("Icon resources can only be patched on Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    enum_name_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t)
    enum_lang_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.WORD, ctypes.c_ssize_t)
    kernel32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    kernel32.LoadLibraryExW.restype = wintypes.HMODULE
    kernel32.FreeLibrary.argtypes = [wintypes.HMODULE]
    kernel32.EnumResourceNamesW.argtypes = [
        wintypes.HMODULE, ctypes.c_void_p, enum_name_proc, ctypes.c_ssize_t]
    kernel32.EnumResourceNamesW.restype = wintypes.BOOL
    kernel32.EnumResourceLanguagesW.argtypes = [
        wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, enum_lang_proc, ctypes.c_ssize_t]
    kernel32.EnumResourceLanguagesW.restype = wintypes.BOOL
    kernel32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    kernel32.BeginUpdateResourceW.restype = wintypes.HANDLE
    kernel32.UpdateResourceW.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
        ctypes.c_void_p, wintypes.DWORD]
    kernel32.UpdateResourceW.restype = wintypes.BOOL
    kernel32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    kernel32.EndUpdateResourceW.restype = wintypes.BOOL
    return kernel32, enum_name_proc, enum_lang_proc


def _icon_images(ico: Path):
    data = ico.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or kind != 1:
        raise SystemExit(f"{ico} is not an ICO file")
    entries, images = [], []
    for index in range(count):
        width, height, colors, res, planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + index * 16)
        entries.append((width, height, colors, res, planes, bits, size))
        images.append(data[offset:offset + size])
    return entries, images


def _group_icon(entries) -> bytes:
    out = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    for index, (width, height, colors, res, planes, bits, size) in enumerate(entries, 1):
        out += struct.pack("<BBBBHHIH", width, height, colors, res, planes, bits, size, index)
    return bytes(out)


def _resource_id(pointer) -> int | None:
    value = int(pointer or 0)
    return (value & 0xFFFF) if not value >> 16 else None  # string-named resources


def _existing_icon_resources(kernel32, enum_name_proc, enum_lang_proc,
                             exe: Path) -> list[tuple[int, int, int]]:
    module = kernel32.LoadLibraryExW(
        str(exe), None, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE)
    if not module:
        raise ctypes.WinError(ctypes.get_last_error())
    found: list[tuple[int, int, int]] = []
    try:
        for kind in (RT_ICON, RT_GROUP_ICON):
            names: list[int] = []

            @enum_name_proc
            def on_name(_module, _type, name, _param, names=names):
                ident = _resource_id(name)
                if ident is not None:
                    names.append(ident)
                return True

            if not kernel32.EnumResourceNamesW(module, ctypes.c_void_p(kind), on_name, 0):
                error = ctypes.get_last_error()
                if error not in (0, 1812):  # ERROR_RESOURCE_TYPE_NOT_FOUND
                    raise ctypes.WinError(error)
            for ident in names:
                languages: list[int] = []

                @enum_lang_proc
                def on_lang(_module, _type, _name, lang, _param, languages=languages):
                    languages.append(lang)
                    return True

                kernel32.EnumResourceLanguagesW(
                    module, ctypes.c_void_p(kind), ctypes.c_void_p(ident), on_lang, 0)
                found.extend((kind, ident, lang) for lang in languages)
    finally:
        kernel32.FreeLibrary(module)
    return found


def _patch_icon_file(source: Path, target: Path, ico: Path) -> None:
    kernel32, enum_name_proc, enum_lang_proc = _win32_libs()
    entries, images = _icon_images(ico)
    shutil.copyfile(source, target)
    existing = _existing_icon_resources(kernel32, enum_name_proc, enum_lang_proc, target)
    update = kernel32.BeginUpdateResourceW(str(target), False)
    if not update:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for kind, ident, lang in existing:
            if not kernel32.UpdateResourceW(update, ctypes.c_void_p(kind),
                                            ctypes.c_void_p(ident), lang, None, 0):
                raise ctypes.WinError(ctypes.get_last_error())
        for index, image in enumerate(images, 1):
            buffer = ctypes.create_string_buffer(image)
            if not kernel32.UpdateResourceW(update, ctypes.c_void_p(RT_ICON),
                                            ctypes.c_void_p(index), 0,
                                            buffer, len(image)):
                raise ctypes.WinError(ctypes.get_last_error())
        group = _group_icon(entries)
        group_buffer = ctypes.create_string_buffer(group)
        if not kernel32.UpdateResourceW(update, ctypes.c_void_p(RT_GROUP_ICON),
                                        ctypes.c_void_p(1), 0,
                                        group_buffer, len(group)):
            raise ctypes.WinError(ctypes.get_last_error())
    except Exception:
        kernel32.EndUpdateResourceW(update, True)
        raise
    if not kernel32.EndUpdateResourceW(update, False):
        raise ctypes.WinError(ctypes.get_last_error())


def patch_python_icons(python_dir: Path) -> None:
    """Give the bundled interpreters Breeze's icon (taskbar and Alt-Tab)."""
    if not APP_ICON.is_file():
        raise SystemExit(f"Missing app icon: {APP_ICON}")
    for name in ("python.exe", "pythonw.exe"):
        exe = python_dir / name
        if not exe.is_file():
            continue
        backup = exe.with_name(exe.name + ".icon-backup")
        exe.replace(backup)
        try:
            _patch_icon_file(backup, exe, APP_ICON)
        except Exception:
            backup.replace(exe)
            raise
        backup.unlink(missing_ok=True)
        log(f"Patched the icon of {name}")


# Windows reads the taskbar/Alt-Tab name from the executable's version
# resource, not from the window title: both FileDescription and ProductName
# are "Python" in the bundled interpreter. Replacing the standalone UTF-16
# value ("Python\0", 14 bytes) with "Breeze\0" keeps every length word intact.
PYTHON_VERSION_VALUE = "Python".encode("utf-16-le") + b"\x00\x00"
BREEZE_VERSION_VALUE = "Breeze".encode("utf-16-le") + b"\x00\x00"


def patch_python_version(python_dir: Path) -> None:
    """Make the bundled interpreters describe themselves as Breeze."""
    for name in ("python.exe", "pythonw.exe"):
        exe = python_dir / name
        if not exe.is_file():
            continue
        data = exe.read_bytes()
        count = data.count(PYTHON_VERSION_VALUE)
        if count == 0:
            log(f"No Python version strings found in {name}")
            continue
        exe.write_bytes(data.replace(PYTHON_VERSION_VALUE, BREEZE_VERSION_VALUE))
        log(f"Patched the version info of {name} ({count} strings)")


def clean_stage(python_dir: Path) -> None:
    """Remove what doesn't survive relocation or isn't needed at runtime."""
    # pip's .exe launchers (pip.exe, breeze.exe, pyside6-*.exe) embed the absolute
    # path of the build machine's python.exe: they would be broken once
    # installed. The app starts with ``pythonw -m breeze`` and the updater
    # uses ``python -m pip``; pip recreates the launchers on the next update.
    scripts = python_dir / "Scripts"
    if scripts.exists():
        for launcher in scripts.glob("*.exe"):
            launcher.unlink()
    # Bytecode caches are rebuilt on demand; leaving them out keeps the
    # installer smaller and avoids stale caches pointing at the build paths.
    for cache in list(python_dir.rglob("__pycache__")):
        shutil.rmtree(cache, ignore_errors=True)
    # PySide6 wheels ship CMake build leftovers (objects-Debug/.../*.cpp.obj)
    # with very deep paths: useless at runtime, and they push the install
    # past Windows' 260-character path limit.
    qml = python_dir / "Lib" / "site-packages" / "PySide6" / "qml"
    for leftover in list(qml.rglob("objects-*")):
        if leftover.is_dir():
            shutil.rmtree(leftover, ignore_errors=True)


# Longest install folder we want to support: "C:\Users\<20 chars>\AppData\Local\
# Programs\Breeze\" is about 80 characters.
INSTALL_DIR_BUDGET = 90
MAX_PATH = 259


def check_path_lengths(stage: Path) -> None:
    """Fail if a file would exceed MAX_PATH once installed in a typical folder."""
    longest = max((f for f in stage.rglob("*") if f.is_file()),
                  key=lambda f: len(str(f.relative_to(stage))))
    relative = len(str(longest.relative_to(stage)))
    log(f"Longest bundled path: {relative} characters ({longest.relative_to(stage)})")
    if INSTALL_DIR_BUDGET + relative > MAX_PATH:
        raise SystemExit(f"{longest.relative_to(stage)} is too long for Windows' path "
                         "limit once installed: remove it in clean_stage()")


def find_iscc() -> Path | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6",
    ]
    for folder in candidates:
        if (folder / "ISCC.exe").exists():
            return folder / "ISCC.exe"
    return None


def compile_installer(version: str) -> Path:
    iscc = find_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 (ISCC.exe) not found: install it from "
                         "https://jrsoftware.org/isdl.php or pass --no-compile")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    run([iscc, "/Q", f"/DAppVersion={version}", f"/DStageDir={STAGE_DIR}",
         f"/DOutputDir={OUTPUT_DIR}", ISS_FILE])
    installer = OUTPUT_DIR / f"breeze-setup-{version}.exe"
    if not installer.exists():
        raise SystemExit(f"Inno Setup didn't produce {installer}")
    return installer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wheel", type=Path,
                        help="install this wheel instead of building the source tree")
    parser.add_argument("--no-compile", action="store_true",
                        help="prepare the bundled Python only, don't run Inno Setup")
    args = parser.parse_args()

    if sys.platform != "win32":
        raise SystemExit("The installer can only be built on Windows")

    version = project_version()
    log(f"Building the installer of version {version}")
    python_dir = extract_python(download_python())
    python = python_dir / "python.exe"
    wheel = args.wheel.resolve() if args.wheel else build_wheel(python)
    install_app(python, wheel)
    patch_python_icons(python_dir)
    patch_python_version(python_dir)
    clean_stage(python_dir)
    check_path_lengths(STAGE_DIR)
    if args.no_compile:
        log(f"Files ready in {STAGE_DIR}")
        return
    installer = compile_installer(version)
    size = installer.stat().st_size / (1 << 20)
    log(f"Installer ready: {installer} ({size:.1f} MB)")


if __name__ == "__main__":
    main()
