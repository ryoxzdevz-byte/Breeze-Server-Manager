"""
Base of the server pages (overview, console, configuration, backups, logs, settings).

Every section has the same header (name, state, folder, Start/Stop) and listens
to the app-wide :class:`ServerEvents` for its server only. Pages are created on
navigation and destroyed when left: :meth:`ServerPage.dispose` disconnects them.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from breeze_core import MinecraftServer

from breeze.core import server_manager as sm
from breeze.core.notifier import get_notifier
from breeze.core.os_utils import open_file_explorer
from breeze.core.translations import translate as _
from breeze.ui.navigator import (
    BACKUPS, CONFIGURATION, CONSOLE, GUIDED_CONFIG, INSTALLED, MOD_CONFIG, MODS,
    PLUGINS, PLAYERS, SERVER, SERVER_LOGS, SERVER_SETTINGS, WHITELIST,
)
from breeze.ui.server_events import ServerEvents
from breeze.ui.tasks import run_task
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.common import button, chip, icon_button, label, set_prop
from breeze.ui.widgets.lifecycle import sync_lifecycle_buttons
from breeze.ui.widgets.status_badge import StatusBadge

SECTION_TITLES: dict[str, str] = {
    SERVER: "Overview",
    CONSOLE: "Console",
    GUIDED_CONFIG: "Config editor",
    CONFIGURATION: "Configuration",
    MODS: "Mods",
    PLUGINS: "Plugins",
    INSTALLED: "Installed",
    MOD_CONFIG: "Mod config",
    PLAYERS: "Players",
    WHITELIST: "Whitelist",
    BACKUPS: "Backups",
    SERVER_LOGS: "Logs",
    SERVER_SETTINGS: "Settings",
}


class ServerHeader(QFrame):
    """A hero panel: identity, state, Auto fix, folder and Start/Stop of a server."""

    def __init__(self, server: MinecraftServer, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ServerHero")
        self.server = server
        s = TOKENS.spacing
        row = QHBoxLayout(self)
        row.setContentsMargins(s.lg, 10, s.lg, 10)
        row.setSpacing(s.md)

        self.monogram = label("", "title")
        self.monogram.setObjectName("HeroMonogram")
        self.monogram.setFixedSize(38, 38)
        self.monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.monogram, 0, Qt.AlignmentFlag.AlignVCenter)

        identity = QVBoxLayout()
        identity.setSpacing(3)
        name_row = QHBoxLayout()
        name_row.setSpacing(s.sm)
        self.name_label = label("", "headline")
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.name_label.setToolTip(f"ID: {server.id}")
        self.name_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        name_row.addWidget(self.name_label)
        self.badge = StatusBadge(server.state)
        name_row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.version_chip = chip("")
        name_row.addWidget(self.version_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        name_row.addStretch(1)
        identity.addLayout(name_row)
        details_row = QHBoxLayout()
        details_row.setSpacing(s.sm)
        self.details_label = label("", "caption")
        self.details_label.setTextFormat(Qt.TextFormat.PlainText)
        details_row.addWidget(self.details_label)
        self.address_button = button("", variant="chip", tooltip=_("Copy address"))
        self.address_button.clicked.connect(self.copy_address)
        details_row.addWidget(self.address_button)
        details_row.addStretch(1)
        identity.addLayout(details_row)
        row.addLayout(identity, 1)

        # A single, evenly spaced action cluster: icon-only tools first, then
        # the lifecycle buttons with one shared width so they line up.
        self.folder_button = icon_button("folder", _("Open server folder"))
        self.folder_button.clicked.connect(lambda: open_file_explorer(self.server.path))
        row.addWidget(self.folder_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.auto_fix_button = button(_("Auto fix"), "wrench", variant="ghost", tone="warning")
        self.auto_fix_button.setMinimumWidth(96)
        self.auto_fix_button.setToolTip(_(
            "Reads the latest log and the console, then repairs the server "
            "without changing its settings"))
        self.auto_fix_button.clicked.connect(self.auto_fix)
        row.addWidget(self.auto_fix_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(s.xs)
        self.start_button = button(_("Start"), "play_arrow", variant="primary")
        self.start_button.setMinimumWidth(92)
        self.restart_button = button(_("Restart"), "restart")
        self.restart_button.setMinimumWidth(92)
        self.stop_button = button(_("Stop"), "stop", variant="secondary", tone="danger")
        self.stop_button.setMinimumWidth(80)
        self.start_button.clicked.connect(self.start)
        self.restart_button.clicked.connect(self.restart)
        self.stop_button.clicked.connect(self.stop)
        row.addWidget(self.start_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.restart_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.stop_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._address = ""
        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(self._restore_address)
        self.refresh()

    def refresh(self) -> None:
        server = self.server
        config = server.config
        self.monogram.setText(_initials(config.name))
        self.monogram.setToolTip(config.name)
        self.name_label.setText(config.name)
        self.name_label.setToolTip(_("{name} · ID: {id}", name=config.name, id=server.id))
        self.version_chip.setText(f"{config.server_type.label} {config.version}")
        self.version_chip.setToolTip(_("Server software and version"))
        self.details_label.setText(f"{config.ram_gb} GB RAM allocated")
        self._address = sm.connection_address(server)
        self.address_button.setText(self._address)
        self.badge.set_state(server.state)
        self.badge.set_activity(sm.activity_label(server))
        set_prop(self, "state", str(server.state))
        self.auto_fix_button.setEnabled(sm.can_auto_fix(server))
        sync_lifecycle_buttons(server, self.start_button,
                               self.restart_button, self.stop_button)
        self.auto_fix_button.setToolTip(_(
            "Reads the latest log and the console, then repairs the server "
            "without changing its settings") if sm.can_auto_fix(server) else _(
            "Stop the server to use Auto fix"))

    def copy_address(self) -> None:
        """Copy the join address, with a short one-click confirmation."""
        if not self._address:
            return
        QGuiApplication.clipboard().setText(self._address)
        self.address_button.setText(_("Copied"))
        self._copy_timer.start(1400)

    def _restore_address(self) -> None:
        self.address_button.setText(self._address)

    def auto_fix(self) -> None:
        run_task(
            sm.auto_fix_server(self.server, list(self.server.output)),
            progress=_("Analyzing logs and repairing the server…"),
            disable=[self.auto_fix_button],
            on_success=self._show_auto_fix_result,
        )

    def _show_auto_fix_result(self, report) -> None:
        name = self.server.config.name
        if report.changed and report.skipped:
            message = _("Breeze fixed {count} issues in {name}; {failed} could not "
                        "be fixed. Backups were saved next to the edited files.",
                        count=len(report.applied), failed=len(report.skipped), name=name)
        elif report.changed:
            message = _("Breeze fixed {count} issues in {name}. "
                        "Backups were saved next to the edited files.",
                        count=len(report.applied), name=name)
        elif report.skipped:
            message = _("Breeze could not fix {count} issues in {name}. "
                        "See the app log.", count=len(report.skipped), name=name)
        elif report.diagnoses and len(report.diagnoses) > 1:
            message = _("Breeze checked the errors reported by {name}. "
                        "They are already fixed or need no change.", name=name)
        else:
            message = _("No known startup error found in the latest log or "
                        "console of {name}.", name=name)
        get_notifier().success(message)

    def start(self) -> None:
        run_task(sm.start_server(self.server), disable=[self.start_button],
                 on_success=lambda _r: self.refresh())

    def restart(self) -> None:
        run_task(sm.restart_server(self.server), disable=[self.restart_button],
                 on_success=lambda _r: self.refresh())

    def stop(self) -> None:
        run_task(sm.stop_server(self.server), disable=[self.stop_button],
                 on_success=lambda _r: self.refresh())


class ServerPage(QWidget):
    """A section of a server. Subclasses fill :attr:`body` and override the ``on_*`` hooks."""

    section = SERVER

    title_changed = Signal(str)
    section_requested = Signal(str, str)  # server_id, section
    edit_file_requested = Signal(str, str)  # server_id, filename
    mod_config_requested = Signal(str, str)  # server_id, config filename
    delete_requested = Signal(str)  # server_id
    clone_requested = Signal(str)  # server_id

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self.server = server
        self._events = events
        self._disposed = False
        self._connections: list[tuple[object, object]] = []
        s = TOKENS.spacing

        root = QVBoxLayout(self)
        root.setContentsMargins(TOKENS.page_padding_x, TOKENS.page_padding_y,
                                TOKENS.page_padding_x, TOKENS.page_padding_y)
        root.setSpacing(s.lg)
        self.header = ServerHeader(server)
        root.addWidget(self.header)
        self.body = QVBoxLayout()
        self.body.setSpacing(s.md)
        root.addLayout(self.body, 1)

        self._listen(events.state_changed, self._on_state_changed)
        self._listen(events.server_updated, self._on_server_updated)
        self._listen(events.busy_changed, self._on_busy_changed)
        self._listen(events.backups_changed, self._on_backups_changed)
        self._listen(events.output_lines, self._on_output)
        self._listen(events.players_changed, self._on_players_changed)

    # ------------------------------------------------------------- lifecycle

    def page_title(self) -> str:
        if self.section == SERVER:
            return self.server.name
        return f"{self.server.name} · {_(SECTION_TITLES[self.section])}"

    def _listen(self, signal, slot) -> None:
        signal.connect(slot)
        self._connections.append((signal, slot))

    def dispose(self) -> None:
        """Disconnect from the app-wide signals (called before ``deleteLater``)."""
        if self._disposed:
            return
        self._disposed = True
        for signal, slot in self._connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections.clear()
        self.on_dispose()

    def go_to(self, section: str) -> None:
        self.section_requested.emit(self.server.id, section)

    # ----------------------------------------------------------------- hooks

    def refresh(self) -> None:
        """Re-read the server (state, busy, settings). Subclasses extend it."""
        self.header.refresh()

    def on_state_changed(self, old: str, new: str) -> None:
        """The server's state changed (``refresh`` is called right after)."""

    def on_output(self, lines: list) -> None:
        """New console lines of the server."""

    def on_backups_changed(self) -> None:
        """A backup of the server was created or deleted."""

    def on_players_changed(self, status) -> None:
        """New online players status of the server (:class:`players.PlayerStatus`)."""

    def on_dispose(self) -> None:
        """Release timers and other resources."""

    # ---------------------------------------------------------------- events

    def _on_state_changed(self, server_id: str, old: str, new: str) -> None:
        if server_id == self.server.id:
            self.on_state_changed(old, new)
            self.refresh()

    def _on_server_updated(self, server_id: str) -> None:
        if server_id == self.server.id:
            self.refresh()
            self.title_changed.emit(self.page_title())

    def _on_busy_changed(self, server_id: str) -> None:
        if server_id == self.server.id:
            self.refresh()

    def _on_backups_changed(self, server_id: str) -> None:
        if server_id == self.server.id:
            self.on_backups_changed()

    def _on_output(self, server_id: str, lines: list) -> None:
        if server_id == self.server.id:
            self.on_output(lines)

    def _on_players_changed(self, server_id: str, status) -> None:
        if server_id == self.server.id:
            self.on_players_changed(status)


def _initials(name: str) -> str:
    """One or two initials for the server hero monogram (never empty)."""
    words = [word for word in name.split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()
