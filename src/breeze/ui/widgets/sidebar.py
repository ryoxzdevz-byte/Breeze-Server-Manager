"""Navigation sidebar: brand, contextual entries, updates and settings at the bottom.

On the dashboard it shows the app menu ("New server", "Dashboard"); on a server's
pages it shows that server as a compact spotlight and its sections, grouped by
what they are for. The section list scrolls on short windows instead of squeezing
the header card.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from breeze_core import MinecraftServer

from breeze.core import player_records, server_manager as sm
from breeze.core.translations import translate as _
from breeze.ui.navigator import (
    BACKUPS, CONFIGURATION, CONSOLE, DASHBOARD, GUIDED_CONFIG, INSTALLED, MOD_CONFIG,
    MODS, PLUGINS, PLAYERS, SERVER, SERVER_LOGS, SERVER_SETTINGS, WHITELIST,
)
from breeze.ui.theme.icons import icon
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.card import Card
from breeze.ui.widgets.common import button, label, separator, set_prop
from breeze.ui.widgets.status_badge import StatusBadge

# (section, label, icon) of the server menu, in order
SERVER_NAV: tuple[tuple[str, str, str], ...] = (
    (SERVER, "Overview", "view-dashboard-outline"),
    (CONSOLE, "Console", "terminal"),
    (GUIDED_CONFIG, "Settings", "tune"),
    (CONFIGURATION, "Config files", "file-cog-outline"),
    (MODS, "Mods", "mod"),
    (PLUGINS, "Plugins", "plugin"),
    (INSTALLED, "Installed", "check-circle-outline"),
    (MOD_CONFIG, "Mod config", "file-cog-outline"),
    (PLAYERS, "Players", "players"),
    (WHITELIST, "Whitelist", "account-check-outline"),
    (BACKUPS, "Backups", "archive-outline"),
    (SERVER_LOGS, "Logs", "file-document-outline"),
    (SERVER_SETTINGS, "Server settings", "cog-outline"),
)

# Visually grouped, but the order of ``section_buttons`` stays the navigation order.
NAV_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("SERVER", (SERVER, CONSOLE, GUIDED_CONFIG, CONFIGURATION)),
    ("CONTENT", (MODS, PLUGINS, INSTALLED, MOD_CONFIG, PLAYERS, WHITELIST)),
    ("MANAGE", (BACKUPS, SERVER_LOGS, SERVER_SETTINGS)),
)

_NAV_BY_SECTION = {section: (text, icon_name) for section, text, icon_name in SERVER_NAV}


class Sidebar(QFrame):
    section_clicked = Signal(str, str)  # server_id, section
    dashboard_clicked = Signal()
    new_server_clicked = Signal()
    updates_clicked = Signal()
    settings_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(TOKENS.sidebar_width)
        s = TOKENS.spacing

        layout = QVBoxLayout(self)
        layout.setContentsMargins(s.md, s.md, s.md, s.md)
        layout.setSpacing(s.sm)

        # The top part is contextual: the app menu, or the sections of the open server
        self._modes = QStackedWidget(self)

        app_menu = QWidget()
        app_layout = QVBoxLayout(app_menu)
        app_layout.setContentsMargins(0, 0, 0, 0)
        app_layout.setSpacing(s.xs)
        self.new_server_button = button(_("New server"), "add", variant="primary",
                                        tooltip=_("New server") + " (Ctrl+N)")
        self.new_server_button.clicked.connect(self.new_server_clicked)
        app_layout.addWidget(self.new_server_button)
        app_layout.addSpacing(s.lg)
        app_layout.addWidget(label(_("WORKSPACE"), "overline"))
        self.dashboard_button = self._nav(_("Dashboard"), "space_dashboard")
        self.dashboard_button.setCheckable(True)
        self.dashboard_button.clicked.connect(self.dashboard_clicked)
        app_layout.addWidget(self.dashboard_button)
        app_layout.addStretch(1)
        self._modes.addWidget(app_menu)

        self._group = QButtonGroup(self)
        self._group.setExclusive(False)
        self._group.addButton(self.dashboard_button)

        server_menu = QWidget()
        server_layout = QVBoxLayout(server_menu)
        server_layout.setContentsMargins(0, 0, 0, 0)
        server_layout.setSpacing(s.sm)
        self.back_button = self._nav(_("All servers"), "arrow_back")
        self.back_button.setToolTip(_("Back to the dashboard"))
        self.back_button.clicked.connect(self.dashboard_clicked)
        server_layout.addWidget(self.back_button)

        self.server_card = Card(padding=s.md)
        self.server_card.setObjectName("ServerSpotlight")
        self.server_card.layout_.setSpacing(s.xs)
        spotlight = QHBoxLayout()
        spotlight.setSpacing(s.sm + 2)
        self.server_monogram = QLabel("", self.server_card)
        self.server_monogram.setObjectName("ServerMonogram")
        self.server_monogram.setFixedSize(38, 38)
        self.server_monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spotlight.addWidget(self.server_monogram, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        self.server_name = label("", "title", wrap=True)
        self.server_name.setTextFormat(Qt.TextFormat.PlainText)
        texts.addWidget(self.server_name)
        self.server_badge = StatusBadge()
        texts.addWidget(self.server_badge, 0, Qt.AlignmentFlag.AlignLeft)
        self.server_details = label("", "mono")
        texts.addWidget(self.server_details)
        spotlight.addLayout(texts, 1)
        self.server_card.layout_.addLayout(spotlight)
        server_layout.addWidget(self.server_card)

        # The section list scrolls independently: on a short window the header
        # card and the bottom actions never get pushed out of the sidebar.
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("SidebarNavScroll")
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setStyleSheet(
            "QScrollArea#SidebarNavScroll, QScrollArea#SidebarNavScroll > QWidget > QWidget "
            "{ background: transparent; }")
        nav_content = QWidget()
        nav_layout = QVBoxLayout(nav_content)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(2)
        self.section_buttons: dict[str, QPushButton] = {}
        for index, (group, sections) in enumerate(NAV_GROUPS):
            if index:
                nav_layout.addSpacing(s.sm)
            nav_layout.addWidget(label(_(group), "overline"))
            for section in sections:
                text, icon_name = _NAV_BY_SECTION[section]
                btn = self._nav(_(text), icon_name)
                btn.setCheckable(True)
                btn.clicked.connect(
                    lambda _c=False, sec=section: self._on_section_clicked(sec))
                nav_layout.addWidget(btn)
                self.section_buttons[section] = btn
        nav_layout.addStretch(1)
        nav_scroll.setWidget(nav_content)
        server_layout.addWidget(nav_scroll, 1)
        self._modes.addWidget(server_menu)

        self.server: MinecraftServer | None = None
        self.section: str | None = None
        self._mode_anim: QPropertyAnimation | None = None
        layout.addWidget(self._modes, 1)

        layout.addWidget(separator(self))
        footer = QFrame()
        footer.setObjectName("SidebarUtility")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(s.xs, s.xs, s.xs, s.xs)
        footer_layout.setSpacing(1)
        footer_head = QHBoxLayout()
        footer_head.setContentsMargins(s.sm, 2, s.sm, 2)
        footer_head.addWidget(label("BREEZE", "overline"))
        footer_head.addStretch(1)
        from breeze.update import get_current_version  # pylint: disable=import-outside-toplevel

        version = label(get_current_version(), "caption")
        version.setObjectName("SidebarUtilityVersion")
        footer_head.addWidget(version)
        footer_layout.addLayout(footer_head)
        self.updates_button = self._nav(_("Check for updates"), "download")
        self.updates_button.clicked.connect(self.updates_clicked)
        footer_layout.addWidget(self.updates_button)
        self.settings_button = self._nav(_("App Settings"), "settings")
        self.settings_button.clicked.connect(self.settings_clicked)
        footer_layout.addWidget(self.settings_button)
        layout.addWidget(footer)

    def _nav(self, text: str, icon_name: str):
        btn = button(text, icon_name, variant="nav", icon_color=TOKENS.palette.text_muted)
        btn.setIcon(icon(icon_name, TOKENS.palette.text_muted, active=TOKENS.palette.accent_text))
        return btn

    def set_active(self, entry: str | None) -> None:
        """Highlight the dashboard entry (nothing on app-log or server pages)."""
        active = entry == DASHBOARD
        self.dashboard_button.setChecked(active)
        self.dashboard_button.setIcon(icon(
            "space_dashboard", TOKENS.palette.accent_text if active
            else TOKENS.palette.text_muted))

    # --------------------------------------------------------- server menu

    @property
    def showing_server(self) -> bool:
        return self._modes.currentIndex() == 1

    def _show_mode(self, index: int) -> None:
        """Switch the contextual panel with a short cross-fade."""
        if self._modes.currentIndex() == index:
            return
        self._modes.setCurrentIndex(index)
        if not self.isVisible():
            return
        target = self._modes.currentWidget()
        if self._mode_anim is not None:
            self._mode_anim.stop()
        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(0.0)
        target.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(TOKENS.motion.normal_ms)
        anim.setEasingCurve(QEasingCurve.Type.OutQuint)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)

        def done() -> None:
            if target.graphicsEffect() is effect:
                target.setGraphicsEffect(None)

        anim.finished.connect(done)
        self._mode_anim = anim
        anim.start()

    def show_app_menu(self) -> None:
        self.server = None
        self.section = None
        self._show_mode(0)

    def show_server(self, server: MinecraftServer, section: str) -> None:
        """Show the sections of ``server``, with ``section`` highlighted."""
        self.server = server
        self.section = section
        self._show_mode(1)
        for sec, _text, icon_name in SERVER_NAV:
            btn = self.section_buttons[sec]
            active = sec == section
            btn.setChecked(active)
            btn.setIcon(icon(icon_name, TOKENS.palette.accent_text if active
                             else TOKENS.palette.text_muted))
        self.refresh_server()
        self._update_conditional_sections()

    def refresh_server(self, server_id: str | None = None) -> None:
        """Re-read name, state and version of the shown server."""
        server = self.server
        if server is None or (server_id is not None and server_id != server.id):
            return
        config = server.config
        self.server_name.setText(config.name)
        self.server_monogram.setText(_monogram(config.name))
        self.server_badge.set_state(server.state)
        self.server_badge.set_activity(sm.activity_label(server))
        self.server_details.setText(f"{config.server_type.label} {config.version}")
        self.server_monogram.setToolTip(config.name)
        set_prop(self.server_card, "state", str(server.state))
        self._update_conditional_sections()

    def _update_conditional_sections(self) -> None:
        """The Whitelist tab exists only while the whitelist property is on."""
        if self.server is None:
            return
        try:
            enabled = player_records.whitelist_enabled(self.server)
        except OSError:
            enabled = False
        self.section_buttons[WHITELIST].setVisible(enabled)

    def _on_section_clicked(self, section: str) -> None:
        if self.server is None:
            return
        if section == WHITELIST and self.section_buttons[WHITELIST].isHidden():
            return
        # Keep the highlight on the current section until the navigation happens
        self.section_buttons[section].setChecked(section == self.section)
        self.section_clicked.emit(self.server.id, section)

    def set_update_available(self, available: bool) -> None:
        set_prop(self.updates_button, "highlight", "true" if available else "false")
        self.updates_button.setText(_("Update available") if available else _("Check for updates"))
        color = TOKENS.palette.warning_text if available else TOKENS.palette.text_muted
        self.updates_button.setIcon(icon("download", color))


def _monogram(name: str) -> str:
    """One or two initials for the server spotlight (never empty)."""
    words = [word for word in name.split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()
