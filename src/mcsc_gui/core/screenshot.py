"""Temporary screenshot of the running Minecraft game window.

Used by the Discord ``/info`` embed only while the host is playing. The caller
attaches the returned PNG to the Discord message and deletes it immediately
afterwards, so no image is left on disk. Everything is best-effort: on a system
where the capture is not possible ``None`` is returned and the embed simply has
no image.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import tempfile
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

# Window titles that belong to the game, never to Breeze itself.
GAME_TITLES = ("minecraft",)


class _Rect(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


def _game_window() -> int | None:
    """Handle of the first visible window whose title looks like Minecraft."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _lparam):  # noqa: ANN001 - ctypes callback
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.casefold()
        if any(name in title for name in GAME_TITLES) and "breeze" not in title:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def _capture(hwnd: int) -> Path | None:
    """Grab ``hwnd`` to a temporary PNG using the Windows GDI."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    rect = _Rect()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    window_dc = user32.GetDC(hwnd)
    if not window_dc:
        return None
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    previous = gdi32.SelectObject(memory_dc, bitmap)
    try:
        if not gdi32.BitBlt(memory_dc, 0, 0, width, height, window_dc, 0, 0, 0x00CC0020):
            return None
        info = _BitmapInfo()
        info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # top-down rows
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer,
                               ctypes.byref(info), 0):
            return None
        from PySide6.QtGui import QImage  # pylint: disable=import-outside-toplevel
        image = QImage(bytes(buffer), width, height, width * 4,
                       QImage.Format.Format_ARGB32)
        if image.isNull():
            return None
        path = Path(tempfile.gettempdir()) / f"breeze-game-{hwnd}.png"
        return path if image.save(str(path), "PNG") else None
    finally:
        gdi32.SelectObject(memory_dc, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)


def game_screenshot() -> Path | None:
    """A temporary screenshot of the Minecraft window, or ``None``."""
    if sys.platform != "win32":
        return None
    try:
        hwnd = _game_window()
        if hwnd is None:
            return None
        return _capture(hwnd)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Game screenshot failed", exc_info=True)
        return None
