"""Check that the bundled server-management library (``breeze_core``) is importable.

Breeze ships ``breeze_core`` inside its own wheel (it is the extended, vendored
server library), so the two packages always live side by side. A broken or
partially removed installation can still leave ``breeze_core`` missing; this
module detects that early and reports it on stderr, before logging is set up.
"""

from __future__ import annotations

from pathlib import Path

# This app ships its own ``breeze_core`` package (the server library plus the
# fork/CraftIP changes). Never replace it with an upstream copy: that would
# silently remove those changes.
VENDORED_CORE = (Path(__file__).resolve().parent.parent / "breeze_core" / "__init__.py").exists()

REPAIR_HINT = "Reinstall Breeze with the latest installer"


def breeze_core_available() -> bool:
    """True if ``breeze_core`` can be imported."""
    try:
        from breeze_core import ServerManager  # pylint: disable=import-outside-toplevel,unused-import
    except ImportError:
        return False
    return True


def ensure_breeze_core() -> None:
    """Make sure the bundled server library is present before anything imports it."""
    if VENDORED_CORE or breeze_core_available():
        return
    raise RuntimeError(f"The bundled breeze_core library is missing. {REPAIR_HINT}.")
