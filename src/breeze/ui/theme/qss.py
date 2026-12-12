"""
Global stylesheet generated from the design tokens (style "OneClient").

Widgets pick a style through dynamic properties instead of ad-hoc stylesheets:

* ``QPushButton[variant="primary" | "secondary" | "danger" | "ghost" | "icon" | "nav"]``
* ``QLabel[role="display" | "headline" | "title" | "muted" | "caption" | "error"]``
* ``QFrame[card="true"]`` and ``QFrame[card="raised"]``

The shell is a monochrome stack of near-black greys: canvas, chrome, cards and
raised menus step up by a few points of luminance and are separated by hairline
borders. Color is reserved for state (emerald online, amber caution, coral
error); primary actions use a soft white fill so the UI never reads as blue.
"""

from __future__ import annotations

import tempfile
from functools import cache
from pathlib import Path

from breeze.ui.theme.tokens import TOKENS, Tokens

_CHECK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round" '
    'stroke-linejoin="round" d="M5 12.5l4.5 4.5L19 7.5"/></svg>'
)
_CHEVRON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="{color}" d="M6 9h12l-6 7z"/></svg>'
)


@cache
def _asset_dir() -> Path:
    """Folder for the small SVG assets QSS needs as files (check marks, arrows)."""
    path = Path(tempfile.gettempdir()) / "breeze-qt-theme"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _asset(name: str, template: str, color: str) -> str:
    path = _asset_dir() / f"{name}-{color.strip('#')}.svg"
    if not path.exists():
        path.write_text(template.format(color=color), encoding="utf-8")
    return path.as_posix()


def build_stylesheet(t: Tokens = TOKENS) -> str:
    """The application-wide QSS."""
    p, r, s, ty, b = t.palette, t.radii, t.spacing, t.typography, t.borders
    check = _asset("check", _CHECK_SVG, p.text_on_accent)
    chevron = _asset("chevron", _CHEVRON_SVG, p.text_muted)
    h = t.control_height
    bw, bev = b.width, b.bevel
    push = max(1, bev - bw)

    return f"""
* {{
    font-family: {ty.family};
    font-size: {ty.body}px;
    color: {p.text};
    outline: none;
}}
QWidget#Root {{
    background: qlineargradient(x1:0, y1:0, x2:0.4, y2:1,
                                stop:0 #0d0f13,
                                stop:0.42 {p.background},
                                stop:1 #07080a);
}}
QWidget#Shell, QStackedWidget#Pages {{
    background: transparent;
}}
QWidget#Page {{
    background: transparent;
}}
QWidget#LogsBrowser {{ background: transparent; }}
QLabel#TitleBarLogo {{ min-width: 22px; min-height: 22px; }}
QLabel#TitleBarBrandText {{
    color: {p.text};
    font-family: {ty.display_family};
    font-size: 14px;
    font-weight: 600;
    letter-spacing: -0.1px;
}}
QFrame#TitleBarDivider {{
    background: {p.border_strong};
    border: none;
}}
QLabel#PageTitle {{
    color: {p.text};
    font-family: {ty.display_family};
    font-size: {ty.title + 1}px;
    font-weight: 500;
    letter-spacing: -0.2px;
}}
QLabel#SidebarBrandIcon {{ min-width: 28px; min-height: 28px; }}
QLabel#SidebarBrandText {{
    color: {p.text};
    font-size: 18px;
    font-weight: 600;
}}
QLabel#SidebarBrandSub {{
    color: {p.text_disabled};
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1px;
}}
QToolTip {{
    background: {p.surface_raised};
    color: {p.text};
    border: {bw}px solid {p.border_strong};
    border-radius: 8px;
    padding: 5px 8px;
    font-size: {ty.caption}px;
}}

/* ---------------------------------------------------------- typography */
QLabel[role="display"] {{
    font-family: {ty.display_family}; font-size: {ty.display}px;
    font-weight: 500; letter-spacing: -0.6px;
}}
QLabel[role="headline"] {{
    font-family: {ty.display_family}; font-size: {ty.headline}px;
    font-weight: 500; letter-spacing: -0.4px;
}}
QLabel[role="title"] {{ font-family: {ty.display_family}; font-size: {ty.title}px; font-weight: 500; }}
QLabel[role="stat"] {{
    font-family: {ty.mono_family};
    font-size: {ty.headline}px;
    font-weight: 500;
    letter-spacing: -0.4px;
}}
QLabel[role="muted"] {{ color: {p.text_muted}; }}
QLabel[role="caption"] {{ color: {p.text_muted}; font-size: {ty.caption}px; }}
QLabel[role="mono"] {{
    color: {p.text_muted}; font-family: {ty.mono_family}; font-size: {ty.caption}px;
}}
QLabel[role="error"] {{ color: {p.danger_text}; font-size: {ty.caption}px; }}
QLabel[role="warning"] {{ color: {p.warning_text}; }}
QLabel[role="overline"] {{
    color: {p.text_disabled}; font-family: {ty.mono_family}; font-size: 10px;
    font-weight: 500; letter-spacing: 1.4px;
}}
QLabel[role="chip"] {{
    color: {p.text_muted};
    background: rgba(255, 255, 255, 8);
    border: {bw}px solid {p.border};
    border-radius: 6px;
    padding: 3px 8px;
    font-family: {ty.mono_family};
    font-size: {ty.caption}px;
    font-weight: 500;
}}
QLabel[role="chip"]:hover {{ border-color: {p.border_strong}; background: rgba(255, 255, 255, 18); }}
QLabel#PageEyebrow {{
    color: {p.text_muted}; font-size: 10px; font-weight: 500; letter-spacing: 1px;
}}
QLabel#DashboardCount {{
    color: {p.text_disabled};
    font-family: {ty.mono_family};
    font-size: {ty.caption}px;
    letter-spacing: 0.4px;
}}

/* --------------------------------------------------------------- cards */
QFrame[card="true"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QFrame[card="true"][state="running"] {{ border-color: rgba(16, 185, 129, 46); }}
QFrame[card="true"][state="starting"],
QFrame[card="true"][state="stopping"] {{ border-color: rgba(245, 158, 11, 54); }}
QFrame[card="raised"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_hover}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border_strong};
    border-radius: {r.card}px;
}}
QFrame[card="true"][clickable="true"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 #17191e, stop:1 #121419);
    border-color: {p.border_strong};
}}
QFrame[card="true"][clickable="true"][state="running"]:hover {{
    border-color: rgba(16, 185, 129, 70);
}}
QFrame[card="true"][clickable="true"]:focus {{
    border-color: {p.accent};
}}
QFrame#ServerHero {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
/* Add-on browser: OneClient-style tiles and compact installed rows. */
QFrame#AddonCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QFrame#AddonCard:hover {{
    border-color: rgba(255, 255, 255, 60);
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_hover}, stop:1 {p.surface_raised});
}}
QFrame#InstalledRow {{
    background: rgba(255, 255, 255, 7);
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}
QFrame#InstalledRow:hover {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
}}
QLabel#HeroMonogram {{
    background: rgba(255, 255, 255, 10);
    color: {p.text};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    font-family: {ty.display_family};
    font-size: 15px;
    font-weight: 600;
}}
QFrame#Sidebar {{
    background: {p.surface};
    border: none;
    border-left: {bw}px solid {p.border};
}}
QFrame#SidebarUtility {{
    background: rgba(255, 255, 255, 6);
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QLabel#SidebarUtilityVersion {{ color: {p.text_disabled}; font-size: 9px; }}
QFrame#TitleBar {{
    background: {p.surface};
    border: none;
    border-bottom: {bw}px solid {p.border};
}}
QFrame#DialogPanel {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface});
    border: {bw}px solid {p.border_strong};
    border-radius: {r.dialog}px;
}}
QLabel#DialogTitle {{
    color: {p.text};
    font-family: {ty.display_family};
    font-size: 20px;
    font-weight: 600;
    letter-spacing: -0.4px;
}}
QWidget#DialogBody {{ background: transparent; }}
QScrollArea#DialogScroll {{ background: transparent; }}

/* Create-server wizard: one progress line, four calm steps. */
QProgressBar#WizardProgress {{
    background: {p.border};
    border: none;
    border-radius: 2px;
}}
QProgressBar#WizardProgress::chunk {{
    background: {p.accent};
    border-radius: 2px;
}}
QLabel#WizardStepKicker {{
    color: {p.text_disabled};
    font-family: {ty.mono_family};
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.2px;
}}
QLabel#WizardTitle {{
    color: {p.text};
    font-family: {ty.display_family};
    font-size: 18px;
    font-weight: 600;
    letter-spacing: -0.3px;
}}
QStackedWidget#WizardStack {{ background: transparent; }}
QFrame#WizardGroup {{
    background: rgba(255, 255, 255, 4);
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}
QFrame#WizardSummary {{
    background: {p.surface_sunken};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}
QLabel#WizardSummaryKey {{ color: {p.text_muted}; font-size: 11px; }}
QLabel#WizardSummaryValue {{ color: {p.text}; font-size: 11px; font-weight: 500; }}

/* Settings sheet: navigation rail + grouped rows with controls on the right. */
QFrame#SettingsNav {{
    background: {p.surface};
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QLabel#SettingsNavVersion {{
    color: {p.text_disabled};
    padding: {s.xs}px {s.sm}px 2px {s.sm}px;
}}
QStackedWidget#SettingsStack, QWidget#SettingsSection,
QScrollArea#SettingsScroll, QScrollArea#SettingsScroll > QWidget > QWidget {{
    background: transparent;
}}
QLabel#SettingsSectionHint {{ color: {p.text_muted}; }}
QFrame#SettingsGroup {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QLabel#SettingsGroupTitle {{
    color: {p.text_muted};
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 1.2px;
}}
QFrame#SettingsRow {{
    background: transparent;
    border: none;
    border-radius: {r.control}px;
}}
QFrame#SettingsRow:hover {{ background: {p.surface_hover}; }}
QLabel#SettingsRowTitle {{ font-size: {ty.body}px; font-weight: 500; }}
QLabel#SettingsRowDescription {{ color: {p.text_muted}; font-size: {ty.caption}px; }}
QFrame#SettingsDivider {{ background: {p.border}; border: none; }}
QFrame#SettingsAboutCard {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QFrame#Separator {{
    background: {p.border};
    max-height: {bw}px; min-height: {bw}px; border: none;
}}

/* Sidebar: one quiet panel for the open server, small group captions. */
QFrame#ServerSpotlight {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.surface_raised});
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QLabel#ServerMonogram {{
    background: rgba(255, 255, 255, 10);
    color: {p.text};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    font-size: 15px;
    font-weight: 600;
}}
QLabel#CardMonogram {{
    background: rgba(255, 255, 255, 9);
    color: {p.text};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    font-family: {ty.display_family};
    font-size: 13px;
    font-weight: 600;
}}
QFrame[card="true"][clickable="true"]:hover QLabel#CardMonogram {{
    background: rgba(255, 255, 255, 14);
    border-color: {p.border_strong};
}}
QFrame#CardPreview {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {p.surface_top}, stop:1 {p.background});
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}
QLabel#CardPreviewImage {{ background: transparent; }}
QLabel#CardPreviewCaption {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 transparent, stop:1 {p.background});
    color: {p.text_muted};
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.1px;
    padding: 12px 10px 6px 10px;
}}
QPushButton#CardAddress {{
    text-align: left;
    background: {p.surface_sunken};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    color: {p.text};
    font-family: {ty.mono_family};
    font-size: 12px;
    padding: 5px {s.sm}px;
}}
QPushButton#CardAddress:hover {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
}}
QLabel#NavGroup {{
    color: {p.text_disabled};
    font-size: 9px;
    font-weight: 500;
    letter-spacing: 1.3px;
    padding: 2px {s.sm}px 0 {s.sm}px;
}}
QFrame#NavDivider {{
    background: {p.border};
    max-height: {bw}px; min-height: {bw}px; border: none;
    margin: {s.xs}px {s.sm}px;
}}

/* Log file rows: each file is its own small panel. */
QFrame#LogFileCard {{
    background: {p.surface_raised};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}
QFrame#LogFileCard:hover {{ border-color: {p.border_strong}; }}
QFrame#LogFileCard[selected="true"] {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
}}
QPushButton#LogFileRow {{
    text-align: left;
    min-height: 40px;
    padding: 2px {s.sm}px;
    background: transparent;
    border: none;
    color: {p.text};
}}
QPushButton#LogFileRow[selected="true"] {{ color: {p.text}; }}
QPushButton#LogFileRow[selected="false"] {{ color: {p.text_muted}; }}
QFrame#LogsToolbar, QFrame#EditorToolbar, QFrame#ViewerHeader {{
    background: {p.surface};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}

/* --------------------------------------------------- guided config & MOTD */
QFrame#GuidedSection {{
    background: {p.surface_raised};
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QFrame#GuidedSectionHeader {{
    background: transparent;
    border: none;
    border-radius: {r.control}px;
    padding: {s.xs}px;
}}
QFrame#GuidedSectionHeader:hover {{ background: {p.surface_hover}; }}
QFrame#GuidedSectionHeader[expanded="true"] QLabel[role="title"] {{ color: {p.text}; }}
QWidget#GuidedSectionBody {{ background: transparent; }}
QLabel#GuidedCount {{
    color: {p.text_muted};
    background: {p.surface_sunken};
    border-radius: {r.control}px;
    padding: 2px {s.sm}px;
    font-size: 10px;
}}
QLabel#GuidedChevron {{ min-width: 16px; }}
QWidget#GuidedOptionRow {{ background: transparent; border-radius: {r.control}px; }}
QWidget#GuidedOptionRow:hover {{ background: {p.surface_hover}; }}
QLabel#GuidedKey {{ color: {p.text}; font-weight: 600; }}
QLabel#GuidedSource {{ color: {p.text_muted}; font-size: 10px; }}
QLabel#GuidedHelp {{ color: {p.text_muted}; }}
QWidget#GuidedControl {{ min-width: 150px; }}
QLabel#MotdPreview {{
    background: {p.surface_sunken};
    border: {bw}px solid {p.border_strong};
    border-radius: {r.control}px;
    padding: {s.sm}px;
}}
QLabel#MotdIcon {{
    background: {p.surface_sunken};
    border: {bw}px dashed {p.border_strong};
    border-radius: {r.control}px;
}}
QPushButton#MotdFormat {{
    min-height: 26px;
    padding: 0 {s.sm}px;
    font-family: {ty.mono_family};
    font-size: 11px;
}}
QLabel#PresenceBadge {{ color: {p.text_muted}; }}

/* -------------------------------------------------------------- players */
QFrame#PlayerCard, QFrame#WhitelistRow {{
    background: {p.surface_raised};
    border: {bw}px solid {p.border};
    border-radius: {r.card}px;
}}
QLabel#PlayerAvatar {{
    background: {p.surface_sunken};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
}}

/* ------------------------------------------------------------ pagination */
QPushButton#PreviousPageButton, QPushButton#NextPageButton {{ min-width: 84px; }}
QLabel#PageLabel {{ min-width: 96px; qproperty-alignment: AlignCenter; }}
QFrame#KindMismatchCard {{ border-color: {p.warning_shadow}; }}
QLabel#InstalledBadge {{
    color: {p.text_muted};
    border: {bw}px solid {p.border_strong};
    border-radius: {r.control}px;
    padding: 2px {s.sm}px;
    font-size: 10px;
}}

/* ------------------------------------------------------------- buttons */
QPushButton {{
    min-height: {h - 2 * bw}px;
    padding: 0 {s.md + 2}px;
    border-radius: {r.control}px;
    border: {bw}px solid {p.border};
    background: rgba(255, 255, 255, 8);
    font-weight: 500;
}}
QPushButton:hover {{ background: {p.surface_hover}; border-color: {p.border_strong}; }}
QPushButton[variant="secondary"]:hover {{
    background: #f2f3f5;
    border-color: #f2f3f5;
    color: #0b0c0e;
}}
QPushButton[variant="secondary"]:pressed {{
    background: #d6d9df; border-color: #d6d9df; color: #0b0c0e;
    padding-top: {push}px;
}}
QPushButton:pressed {{ background: {p.surface_sunken}; padding-top: {push}px; }}
QPushButton:focus {{ border-color: {p.accent_border}; }}
QPushButton:disabled {{
    color: {p.text_disabled};
    background: rgba(255, 255, 255, 4);
    border: {bw}px solid {p.border};
}}
QPushButton[variant="primary"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 #f7f8fa, stop:1 #e6e8ed);
    border: {bw}px solid rgba(255, 255, 255, 110);
    color: {p.text_on_accent};
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background: #ffffff;
    border-color: rgba(255, 255, 255, 150);
}}
QPushButton[variant="primary"]:pressed {{
    background: {p.accent_pressed}; border-color: {p.accent_pressed};
    padding-top: {push}px;
}}
QPushButton[variant="primary"]:focus {{ border-color: #ffffff; }}
QPushButton[variant="primary"][tone="success"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 #f7f8fa, stop:1 #e6e8ed);
    border-color: rgba(255, 255, 255, 110);
    color: {p.text_on_accent};
}}
QPushButton[variant="primary"][tone="success"]:hover {{
    background: #ffffff; border-color: rgba(255, 255, 255, 150);
    color: {p.text_on_accent};
}}
QPushButton[variant="primary"][tone="danger"]:hover {{
    background: {p.danger}; border-color: {p.danger}; color: #ffffff;
}}
QPushButton[variant="primary"]:disabled {{
    background: {p.surface_hover}; color: {p.text_disabled};
    border: {bw}px solid {p.border};
}}
QPushButton[variant="danger"] {{
    background: {p.danger};
    border: {bw}px solid {p.danger};
    color: #ffffff;
}}
QPushButton[variant="danger"]:hover {{
    background: {p.danger_hover}; border-color: {p.danger_hover};
}}
QPushButton[variant="danger"]:pressed {{ padding-top: {push}px; }}
QPushButton[variant="danger"]:focus {{ border-color: {p.text}; }}
QPushButton[variant="danger"]:disabled {{
    background: {p.surface_hover}; color: {p.text_disabled};
    border: {bw}px solid {p.border};
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: {bw}px solid transparent;
    color: {p.text_muted};
}}
QPushButton[variant="ghost"]:hover {{ background: {p.surface_hover}; color: {p.text}; }}
QPushButton[variant="ghost"]:pressed {{ padding-top: {push}px; }}
QPushButton[variant="ghost"]:focus {{ border-color: {p.accent}; }}
QPushButton[variant="ghost"][tone="danger"] {{ color: {p.danger_text}; }}
QPushButton[variant="ghost"][tone="danger"]:hover {{ background: {p.danger_soft}; }}
/* Intent colors: hover tells what a button does before it is clicked. */
QPushButton[variant="secondary"][tone="danger"] {{
    background: rgba(239, 68, 68, 18);
    border-color: rgba(239, 68, 68, 62);
    color: {p.danger_text};
}}
QPushButton[variant="secondary"][tone="danger"]:hover {{
    background: {p.danger}; border-color: {p.danger}; color: #ffffff;
}}
QPushButton[variant="ghost"][tone="danger"]:hover {{
    background: rgba(239, 68, 68, 26); border-color: rgba(239, 68, 68, 70);
    color: {p.danger_text};
}}
QPushButton[variant="secondary"][tone="success"]:hover,
QPushButton[variant="ghost"][tone="success"]:hover {{
    background: {p.success_soft}; border-color: {p.success}; color: {p.success_text};
}}
QPushButton[variant="secondary"][tone="warning"]:hover,
QPushButton[variant="ghost"][tone="warning"]:hover {{
    background: {p.warning_soft}; border-color: {p.warning_shadow}; color: {p.warning_text};
}}
QPushButton[variant="icon"] {{
    min-height: 30px; max-height: 30px; min-width: 30px; max-width: 30px;
    padding: 0;
    background: transparent;
    border: {bw}px solid transparent;
    border-radius: {r.control}px;
}}
QPushButton[variant="chip"] {{
    min-height: 23px; max-height: 23px;
    padding: 0 {s.sm + 2}px;
    background: rgba(255, 255, 255, 8);
    border: {bw}px solid {p.border};
    border-radius: {r.pill}px;
    color: {p.text_muted};
    font-family: {ty.mono_family};
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 0.2px;
}}
QPushButton[variant="chip"]:hover {{
    background: {p.surface_hover};
    border-color: {p.border_strong};
    color: {p.text};
}}
QPushButton[variant="chip"]:pressed {{ padding-top: {bw}px; }}
QPushButton[variant="chip"]:focus {{ border-color: {p.accent_border}; }}
QPushButton[variant="icon"]:hover {{ background: {p.surface_hover}; border-color: {p.border}; }}
QPushButton[variant="icon"]:pressed {{ background: {p.surface_sunken}; padding-top: {bw}px; }}
QPushButton[variant="icon"]:focus {{ border-color: {p.accent}; }}
QPushButton[variant="icon"]:disabled {{ background: transparent; border-color: transparent; }}
QPushButton[variant="step"] {{
    min-height: 26px; max-height: 26px; min-width: 26px; max-width: 26px;
    padding: 0;
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    background: {p.surface_raised};
    color: {p.text};
}}
QPushButton[variant="step"]:hover {{
    background: {p.surface_hover}; border-color: {p.border_strong};
}}
QPushButton[variant="step"]:pressed {{ background: {p.surface_sunken}; padding-top: {bw}px; }}
QPushButton[variant="step"]:focus {{ border-color: {p.accent}; }}
QWidget#NumberControl {{ background: transparent; }}
QLabel#NumberUnit {{ color: {p.text_muted}; padding-left: 2px; }}
QPushButton[variant="window"] {{
    min-height: 26px; max-height: 26px; min-width: 32px; max-width: 32px;
    padding: 0; margin: 0 2px;
    border: {bw}px solid transparent; border-radius: {r.control}px;
    background: transparent;
}}
QPushButton[variant="window"]:hover {{ background: {p.surface_hover}; border-color: {p.border}; }}
QPushButton[variant="window"]:pressed {{ background: {p.surface_sunken}; padding-top: {bw}px; }}
QPushButton[variant="window"][tone="danger"] {{ border-color: transparent; background: transparent; }}
QPushButton[variant="window"][tone="danger"]:hover {{ background: {p.danger}; border-color: {p.danger}; }}
QPushButton[variant="nav"] {{
    text-align: left;
    padding: 0 {s.md - bw}px;
    min-height: 34px;
    background: transparent;
    border: {bw}px solid transparent;
    border-radius: {r.control}px;
    color: {p.text_muted};
    font-weight: 500;
}}
QPushButton[variant="nav"]:hover {{
    background: rgba(255, 255, 255, 7); color: {p.text};
}}
QPushButton[variant="nav"]:pressed {{ padding-top: {bw}px; }}
QPushButton[variant="nav"]:checked {{
    background: {p.surface_hover};
    color: {p.text};
    border: {bw}px solid transparent;
    font-weight: 500;
}}
QPushButton[variant="nav"]:checked:hover {{
    background: {p.surface_hover};
}}
QPushButton[variant="nav"]:checked:focus {{ border-color: {p.accent}; }}
QPushButton[variant="nav"]:focus {{ border-color: {p.accent}; }}
QPushButton[variant="nav"][highlight="true"] {{
    background: {p.warning_soft}; color: {p.warning_text};
}}
QPushButton[variant="nav"][highlight="true"]:hover {{
    background: {p.warning_shadow}; color: {p.warning_text};
}}
QPushButton[variant="tab"] {{
    min-height: {h - 2 * bw}px;
    padding: 0 {s.lg}px;
    background: transparent;
    border: {bw}px solid transparent;
    border-radius: {r.control}px;
    color: {p.text_muted}; font-weight: 500;
}}
QPushButton[variant="tab"]:hover {{ background: {p.surface_hover}; color: {p.text}; }}
QPushButton[variant="tab"]:checked {{
    background: {p.surface_hover}; border-color: {p.border_strong};
    color: {p.text};
}}
QPushButton[variant="tab"]:focus {{ border-color: {p.accent}; }}

/* -------------------------------------------------------------- inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    min-height: {h - 2 * bw}px;
    padding: 0 {s.md - bw}px;
    background: {p.surface_sunken};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    selection-background-color: {p.accent};
    selection-color: {p.text_on_accent};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {p.border_strong};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {p.accent_border}; background: {p.surface_raised};
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: {p.text_disabled}; background: {p.background}; border-color: {p.border};
}}
QLineEdit[invalid="true"] {{ border-color: {p.danger}; }}
QComboBox {{ padding-right: 28px; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url("{chevron}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView, QListView#CompleterPopup {{
    background: {p.surface_raised};
    border: {bw}px solid {p.border_strong};
    border-radius: {r.control}px;
    padding: 3px;
    selection-background-color: {p.surface_hover};
    selection-color: {p.text};
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}

QCheckBox {{ spacing: {s.sm + 2}px; }}
QCheckBox::indicator {{
    width: 15px; height: 15px;
    border-radius: 3px;
    border: {bw}px solid {p.border_strong};
    background: {p.surface_sunken};
}}
QCheckBox::indicator:hover {{ border-color: {p.text_muted}; }}
QCheckBox::indicator:checked {{
    background: {p.accent};
    border-color: {p.accent};
    image: url("{check}");
}}
QCheckBox::indicator:disabled {{ border-color: {p.border}; background: {p.background}; }}
QCheckBox::indicator:checked:disabled {{ background: {p.text_disabled}; }}
QCheckBox:focus {{ color: {p.text}; }}

QSlider::groove:horizontal {{
    height: 4px; border-radius: 2px; background: {p.surface_sunken};
}}
QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {p.accent}; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -5px 0;
    border-radius: 7px; background: {p.text}; border: {bw}px solid {p.background};
}}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}
QSlider:focus::handle:horizontal {{ border-color: {p.accent}; }}
QSlider::sub-page:horizontal:disabled {{ background: {p.text_disabled}; }}

QProgressBar {{
    min-height: 6px; max-height: 6px;
    background: {p.surface_sunken}; border: none; border-radius: 3px;
    text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}

/* ---------------------------------------------------- console & tables */
QPlainTextEdit#Console {{
    background: {p.console_background};
    border: {bw}px solid {p.console_border};
    border-radius: {r.control}px;
    padding: {s.sm}px {s.md}px;
    font-family: {ty.mono_family};
    font-size: 12px;
    selection-background-color: {p.surface_hover};
    selection-color: {p.text};
}}
QTableView, QTreeView {{
    background: {p.surface_raised};
    alternate-background-color: {p.surface};
    border: {bw}px solid {p.border};
    border-radius: {r.control}px;
    gridline-color: {p.border};
    selection-background-color: {p.surface_hover};
    selection-color: {p.text};
}}
QTableView::item, QTreeView::item {{ padding: 5px 9px; min-height: 30px; }}
QHeaderView::section {{
    background: {p.surface};
    color: {p.text_muted};
    border: none;
    border-bottom: {bw}px solid {p.border};
    padding: 7px 9px;
    font-size: 10px;
    font-weight: 500;
    letter-spacing: 0.5px;
}}
QTableCornerButton::section {{ background: {p.surface}; border: none; }}

/* ---------------------------------------------------------- scrollbars */
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 6px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: rgba(255, 255, 255, 26); border-radius: 3px; min-height: 32px; min-width: 32px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background: {p.text_disabled};
}}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenu {{
    background: {p.surface_raised};
    border: {bw}px solid {p.border_strong};
    border-radius: {r.card}px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 18px 7px 23px;
    margin: 1px 2px;
    border-radius: {r.control}px;
}}
QMenu::icon {{ padding-left: 15px; }}
QMenu::item:selected {{ background: {p.surface_hover}; color: {p.text}; }}
QMenu::item:disabled {{ color: {p.text_disabled}; }}
QMenu::separator {{ height: {bw}px; background: {p.border}; margin: 5px 10px; }}
QWidget#DangerMenuItem {{ background: transparent; }}
QWidget#DangerMenuItem[active="true"] {{ background: {p.danger}; }}
QLabel#DangerMenuItemText {{ color: {p.danger_text}; background: transparent; }}
QLabel#DangerMenuItemText:disabled {{ color: {p.text_disabled}; }}
QWidget#DangerMenuItem[active="true"] QLabel#DangerMenuItemText {{ color: #ffffff; }}
QLabel#DangerMenuItemIcon {{ background: transparent; }}
"""
