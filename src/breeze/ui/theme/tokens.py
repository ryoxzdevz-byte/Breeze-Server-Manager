"""
Design tokens: the single source of truth for the look of the app (FR-027).

Widgets never hard-code colors or sizes: they read them from :data:`TOKENS`, and
the global stylesheet is generated from them (see :mod:`.qss`). A light theme
would be another :class:`Palette` instance.

Style "Graphite": a monochrome, near-black shell. Everything is built from
layered grey surfaces separated by hairline borders, with one light accent for
primary actions and focus. The canvas is ``#09090b``, panels and cards use
``#111114``, hover and raised rows use ``#17171b``, and every outline is the
single hairline ``#242429``. Text is ``#f4f4f5`` with ``#a1a1aa`` for secondary
lines. Color is reserved for state only: emerald online, amber caution, coral
error. Spacing is deliberately tight so panels read as one layered surface
instead of separate blocks.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Palette:
    """Colors (hex or rgba strings understood by both QSS and QColor)."""

    background: str = "#09090b"       # page canvas: near-black
    surface: str = "#111114"          # sidebar, title bar, chrome
    surface_raised: str = "#111114"   # cards, tiles, panels
    surface_top: str = "#17171b"      # top edge of the soft card gradient
    surface_hover: str = "#17171b"    # hover, menus, elevated rows
    surface_sunken: str = "#09090b"   # inputs, console
    border: str = "#242429"           # every hairline
    border_strong: str = "#34343a"
    overlay: str = "rgba(0, 0, 0, 214)"

    text: str = "#f4f4f5"             # primary text
    text_muted: str = "#a1a1aa"       # secondary text
    text_disabled: str = "#71717a"    # disabled, captions
    text_on_accent: str = "#09090b"

    accent: str = "#f4f4f5"           # light monochrome action
    accent_hover: str = "#ffffff"
    accent_pressed: str = "#d4d4d8"
    accent_shadow: str = "#2a2a30"
    accent_soft: str = "rgba(255, 255, 255, 16)"
    accent_text: str = "#f4f4f5"
    accent_border: str = "rgba(255, 255, 255, 90)"

    danger: str = "#ef6b6b"           # error / destructive
    danger_hover: str = "#f58a8a"
    danger_shadow: str = "#5c2020"
    danger_text: str = "#f0a3a3"
    danger_soft: str = "rgba(239, 107, 107, 28)"
    warning: str = "#f0b95a"          # caution
    warning_text: str = "#f0cd8a"
    warning_shadow: str = "#5a421a"
    warning_soft: str = "rgba(240, 185, 90, 26)"
    info: str = "#a1a1aa"             # neutral information
    success: str = "#3ddc97"          # online / healthy
    success_text: str = "#93ecc4"
    success_ink: str = "#04150f"
    success_soft: str = "rgba(61, 220, 151, 24)"
    dirt: str = "#71717a"             # secondary decorative color

    console_background: str = "#09090b"
    console_border: str = "#242429"


@dataclass(frozen=True)
class Radii:
    card: int = 12
    dialog: int = 16
    control: int = 8
    pill: int = 999


@dataclass(frozen=True)
class Borders:
    width: int = 1       # every outline
    bevel: int = 1       # subtle pressed edge of buttons
    card_bevel: int = 0  # cards are flat panels


@dataclass(frozen=True)
class Spacing:
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 20
    xxl: int = 26


@dataclass(frozen=True)
class Typography:
    # Poppins ships in static/fonts (OFL), with system fallbacks if missing.
    display_family: str = '"Poppins", "Segoe UI Variable Display", "Inter", "Segoe UI", sans-serif'
    family: str = '"Poppins", "Segoe UI Variable Text", "Inter", "Segoe UI", sans-serif'
    mono_family: str = '"Geist Mono", "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'
    # Scale (px): caption, body, title, headline, display
    caption: int = 10
    body: int = 13
    title: int = 14
    headline: int = 19
    display: int = 23


@dataclass(frozen=True)
class Motion:
    # Slightly longer, softer curves: closer to a music app than a native dialog.
    fast_ms: int = 160
    normal_ms: int = 220
    slow_ms: int = 280


@dataclass(frozen=True)
class Tokens:
    palette: Palette = field(default_factory=Palette)
    radii: Radii = field(default_factory=Radii)
    borders: Borders = field(default_factory=Borders)
    spacing: Spacing = field(default_factory=Spacing)
    typography: Typography = field(default_factory=Typography)
    motion: Motion = field(default_factory=Motion)

    sidebar_width: int = 216
    title_bar_height: int = 46
    control_height: int = 32
    # Inner padding of a full page. Embedded widgets use zero, so their content
    # lines up with the page header instead of being inset twice.
    page_padding_x: int = 20
    page_padding_y: int = 16


TOKENS = Tokens()
