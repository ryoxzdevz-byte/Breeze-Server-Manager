"""The in-game screenshot is optional and never left behind."""

import sys

from mcsc_gui.core import screenshot


def test_screenshot_is_skipped_outside_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert screenshot.game_screenshot() is None


def test_window_lookup_is_skipped_on_other_platforms(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert screenshot._game_window() is None  # pylint: disable=protected-access


def test_capture_failure_returns_none_instead_of_raising(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(screenshot, "_game_window", lambda: 123)

    def boom(_hwnd):
        raise OSError("GDI unavailable")

    monkeypatch.setattr(screenshot, "_capture", boom)

    assert screenshot.game_screenshot() is None
