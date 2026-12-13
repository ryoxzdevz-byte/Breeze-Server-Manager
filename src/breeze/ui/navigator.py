"""
Page navigation inside the main window's ``QStackedWidget`` (FR-022).

The dashboard is persistent; detail and editor pages are created on every
navigation and destroyed when left (their ``dispose()`` is called first, then
``deleteLater``). A page can block leaving (e.g. unsaved changes) by
implementing ``can_leave() -> bool`` and ``confirm_leave(proceed)``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    Signal,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QScrollArea, QStackedWidget, QWidget
from shiboken6 import isValid

from breeze.ui.theme.tokens import TOKENS

logger = logging.getLogger(__name__)

DASHBOARD = "dashboard"
LOGS = "logs"  # app-wide log browser (not a server section)
# Sections of a server page, in sidebar order (the sidebar becomes contextual on them)
SERVER = "server"  # overview
CONSOLE = "console"
GUIDED_CONFIG = "guided_config"  # one guided editor, grouped by what options do
CONFIGURATION = "configuration"  # advanced: raw config files
MODS = "mods"
PLUGINS = "plugins"
INSTALLED = "installed"
MOD_CONFIG = "mod_config"  # editable settings of the installed mods
PLAYERS = "players"
WHITELIST = "whitelist"  # shown only when the whitelist property is enabled
BACKUPS = "backups"
SERVER_LOGS = "server_logs"  # one server's Minecraft logs and crash reports
SERVER_SETTINGS = "server_settings"
SERVER_SECTIONS = (
    SERVER, CONSOLE, GUIDED_CONFIG, CONFIGURATION, MODS, PLUGINS, INSTALLED,
    MOD_CONFIG, PLAYERS, WHITELIST, BACKUPS, SERVER_LOGS, SERVER_SETTINGS,
)
EDITOR = "editor"  # a config file, opened from the configuration section
MOD_CONFIG_EDITOR = "mod_config_editor"  # one mod config, opened from Mod config


def section_of(route: "Route") -> str | None:
    """The server section a route belongs to (editors belong to their list page)."""
    if route.kind in SERVER_SECTIONS:
        return route.kind
    if route.kind == EDITOR:
        return CONFIGURATION
    if route.kind == MOD_CONFIG_EDITOR:
        return MOD_CONFIG
    return None


@dataclass(frozen=True)
class Route:
    kind: str
    args: tuple[str, ...] = ()


PageFactory = Callable[[Route], QWidget | None]


class Navigator(QObject):
    page_changed = Signal(str)  # route kind

    def __init__(self, stack: QStackedWidget, dashboard: QWidget, factory: PageFactory,
                 parent: QObject | None = None, *, animate: bool = True) -> None:
        super().__init__(parent)
        self._stack = stack
        self._dashboard = dashboard
        self._factory = factory
        self._animate = animate
        self._history: list[Route] = [Route(DASHBOARD)]
        self._anim: QParallelAnimationGroup | None = None
        if stack.indexOf(dashboard) < 0:
            stack.addWidget(dashboard)
        stack.setCurrentWidget(dashboard)

    # ------------------------------------------------------------ properties

    @property
    def current_route(self) -> Route:
        return self._history[-1]

    @property
    def current_page(self) -> QWidget:
        return self._stack.currentWidget()

    @property
    def can_go_back(self) -> bool:
        return len(self._history) > 1

    @property
    def history(self) -> list[Route]:
        return list(self._history)

    # -------------------------------------------------------------- actions

    def to_dashboard(self) -> None:
        self._go(Route(DASHBOARD), mode="reset")

    def to_logs(self) -> None:
        """Open the app-wide log browser."""
        self._go(Route(LOGS), mode="push")

    def to_server(self, server_id: str) -> None:
        """Open a server's overview."""
        self.to_section(server_id, SERVER)

    def to_section(self, server_id: str, section: str) -> None:
        """Open a section of a server. Sections are siblings: "back" goes to the dashboard."""
        if section not in SERVER_SECTIONS:
            raise ValueError(f"Unknown server section: {section!r}")
        self._go(Route(section, (server_id,)), mode="section")

    def to_editor(self, server_id: str, filename: str) -> None:
        self._go(Route(EDITOR, (server_id, filename)), mode="push")

    def to_mod_config_editor(self, server_id: str, filename: str) -> None:
        """Open one installed mod's config file (back returns to Mod config)."""
        self._go(Route(MOD_CONFIG_EDITOR, (server_id, filename)), mode="push")

    def back(self) -> None:
        if not self.can_go_back:
            return
        self._go(self._history[-2], mode="back")

    def reload(self) -> None:
        """Recreate the current page (e.g. after the server was renamed)."""
        if self.current_route.kind != DASHBOARD:
            self._go(self.current_route, mode="replace", force=True)

    def dispose(self) -> None:
        """Destroy the current page (if not the dashboard): the navigator is being replaced."""
        if self._anim is not None:
            self._anim.stop()
        page = self.current_page
        if page is not None and page is not self._dashboard:
            self._destroy(page)

    # ------------------------------------------------------------ internals

    def _go(self, route: Route, *, mode: str, force: bool = False) -> None:
        if route == self.current_route and not force:
            return
        page = self.current_page
        can_leave = getattr(page, "can_leave", None)
        if can_leave is not None and not can_leave():
            confirm = getattr(page, "confirm_leave", None)
            if confirm is not None:
                confirm(lambda: self._navigate(route, mode))
            return
        self._navigate(route, mode)

    def _navigate(self, route: Route, mode: str) -> None:
        if route.kind == DASHBOARD:
            new_page: QWidget | None = self._dashboard
        else:
            new_page = self._factory(route)
            if new_page is None:  # e.g. the server doesn't exist anymore
                logger.warning(f"Can't open {route}")
                return

        if mode == "reset":
            self._history = [Route(DASHBOARD)]
        elif mode == "back":
            self._history.pop()
        elif mode == "replace":
            self._history[-1] = route
        elif mode == "section":
            self._history = [Route(DASHBOARD), route]
        else:
            self._history.append(route)
        if self._history[-1] != route:
            self._history.append(route)

        old_page = self.current_page
        if new_page is not self._dashboard:
            self._stack.addWidget(new_page)
        self._stack.setCurrentWidget(new_page)
        self._reset_scroll(new_page)
        if old_page is not self._dashboard and old_page is not new_page:
            self._destroy(old_page)
        self._fade_in(new_page)
        self.page_changed.emit(route.kind)

    @staticmethod
    def _reset_scroll(page: QWidget | None) -> None:
        """Every opened page starts at the top, never at the previous page's offset."""
        if page is None:
            return
        for area in page.findChildren(QScrollArea):
            area.verticalScrollBar().setValue(0)
            area.horizontalScrollBar().setValue(0)

    def _destroy(self, page: QWidget) -> None:
        if not isValid(page):
            return
        dispose = getattr(page, "dispose", None)
        if dispose is not None:
            try:
                dispose()
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("Error disposing a page")
        self._stack.removeWidget(page)
        page.deleteLater()

    def _fade_in(self, page: QWidget) -> None:
        """A soft rise: the page fades in while sliding up a few pixels."""
        if not self._animate:
            return
        if self._anim is not None:
            self._anim.stop()
        effect = QGraphicsOpacityEffect(page)
        effect.setOpacity(0.0)
        page.setGraphicsEffect(effect)

        resting = page.pos()
        lifted = QPoint(resting.x(), resting.y() + 10)
        page.move(lifted)

        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(TOKENS.motion.normal_ms + 40)
        fade.setEasingCurve(QEasingCurve.Type.OutQuint)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)

        slide = QPropertyAnimation(page, b"pos", self)
        slide.setDuration(TOKENS.motion.normal_ms + 40)
        slide.setEasingCurve(QEasingCurve.Type.OutQuint)
        slide.setStartValue(lifted)
        slide.setEndValue(resting)

        anim = QParallelAnimationGroup(self)
        anim.addAnimation(fade)
        anim.addAnimation(slide)

        def _done() -> None:
            if isValid(page):
                page.setGraphicsEffect(None)
                page.move(resting)

        anim.finished.connect(_done)
        self._anim = anim
        anim.start()
