"""
Design tokens: the single source of truth for the look of the app (FR-027).

Widgets never hard-code colors or sizes: they read them from :data:`TOKENS`, and
the global stylesheet is generated from them (see :mod:`.qss`). A light theme
would be another :class:`Palette` instance.

Style "Graphite": near-black surfaces, quiet gray borders and a neutral light
accent. It stays deliberately flat (no gradients) so it reads like a normal
desktop tool instead of a decorated showcase. The 4.1.4 refresh keeps that
identity but softens the surfaces, widens the radii and tightens the typography
so the shell feels lighter and more modern.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Palette:
    """Colors (hex or rgba strings understood by both QSS and QColor)."""

    background: str = "#07070a"
    surface: str = "#0c0c11"          # sidebar, title bar, inset panels
    surface_raised: str = "#121218"   # cards, tiles, toasts
    surface_hover: str = "#1b1b23"
    surface_sunken: str = "#050507"   # inputs, empty segments
    border: str = "#23232c"
    border_strong: str = "#3a3a46"
    overlay: str = "rgba(0, 0, 0, 210)"

    text: str = "#f2f2f5"
    text_muted: str = "#a6a6b0"
    text_disabled: str = "#5f5f6a"
    text_on_accent: str = "#08080a"

    accent: str = "#f0f0f3"           # neutral light accent, not a color wash
    accent_hover: str = "#ffffff"
    accent_pressed: str = "#cfcfd7"
    accent_shadow: str = "#4b4b52"
    accent_soft: str = "rgba(240, 240, 243, 22)"
    accent_text: str = "#e2e2e8"

    danger: str = "#e5484d"
    danger_hover: str = "#f2555a"
    danger_shadow: str = "#6b1f22"
    danger_text: str = "#ff8d91"
    danger_soft: str = "rgba(229, 72, 77, 28)"
    warning: str = "#d9a13b"
    warning_text: str = "#e7b861"
    warning_shadow: str = "#5a4318"
    warning_soft: str = "rgba(217, 161, 59, 24)"
    info: str = "#7aa2f7"
    success: str = "#4caf6d"
    success_text: str = "#83d69f"
    success_soft: str = "rgba(76, 175, 109, 26)"
    dirt: str = "#8a8f98"             # secondary decorative color

    console_background: str = "#050506"
    console_border: str = "#1c1c22"


@dataclass(frozen=True)
class Radii:
    card: int = 14
    dialog: int = 18
    control: int = 9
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
    xl: int = 24
    xxl: int = 32


@dataclass(frozen=True)
class Typography:
    # Bundled in static/fonts (OFL), with system fallbacks if missing.
    display_family: str = '"Segoe UI Variable Display", "Inter", "Segoe UI", sans-serif'
    family: str = '"Segoe UI Variable Text", "Inter", "Segoe UI", sans-serif'
    mono_family: str = '"Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace'
    # Scale (px): caption, body, title, headline, display
    caption: int = 11
    body: int = 13
    title: int = 14
    headline: int = 21
    display: int = 25


@dataclass(frozen=True)
class Motion:
    fast_ms: int = 150
    normal_ms: int = 180
    slow_ms: int = 200


@dataclass(frozen=True)
class Tokens:
    palette: Palette = field(default_factory=Palette)
    radii: Radii = field(default_factory=Radii)
    borders: Borders = field(default_factory=Borders)
    spacing: Spacing = field(default_factory=Spacing)
    typography: Typography = field(default_factory=Typography)
    motion: Motion = field(default_factory=Motion)

    sidebar_width: int = 240
    title_bar_height: int = 58
    control_height: int = 36
    # Inner padding of a full page. Embedded widgets use zero, so their content
    # lines up with the page header instead of being inset twice.
    page_padding_x: int = 28
    page_padding_y: int = 22


TOKENS = Tokens()
