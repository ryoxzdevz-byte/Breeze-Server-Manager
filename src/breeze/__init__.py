"""Public package interface for Breeze."""

from ._breeze_core_check import ensure_breeze_core

# Must run before anything imports the server library (``breeze_core``): see _breeze_core_check
ensure_breeze_core()

__all__ = ["main"]


def main() -> int:
    """Application entry point used by the package CLI (``breeze``)."""
    # Imported lazily so that importing a subpackage (e.g. ``breeze.core``)
    # doesn't load Qt.
    from .qt_main import main as qt_main  # pylint: disable=import-outside-toplevel

    return qt_main()
