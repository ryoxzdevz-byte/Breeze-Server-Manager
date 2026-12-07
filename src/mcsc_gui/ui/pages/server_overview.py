"""Server overview: resources, players, logs with a command input, connection,
latest backups, config files."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcsc import Backup, MinecraftServer, ServerState

from mcsc_gui.config import settings as mcssettings
from mcsc_gui.core import command_suggestions, craftip
from mcsc_gui.core import players
from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui import backup_actions
from mcsc_gui.ui.config_files import config_file_label, visible_config_files
from mcsc_gui.ui.dialogs.stats_history import StatsHistoryDialog
from mcsc_gui.ui.navigator import BACKUPS, CONFIGURATION, SERVER
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.tasks import run_task, toasts
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.usage import (
    UsageHistory,
    filter_poll_lines,
    mark_poll_requested,
    usage_history,
)
from mcsc_gui.ui.widgets.backup_list import RecentBackups
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import button, icon_button, label, separator
from mcsc_gui.ui.widgets.console import ConsoleView
from mcsc_gui.ui.widgets.player_list import PlayerList
from mcsc_gui.ui.widgets.stat_tile import StatTile

USAGE_INTERVAL_MS = 1000
TPS_POLL_MS = 30000
SIDE_WIDTH = 400


def _card_title(text: str, action: QWidget | None = None) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(TOKENS.spacing.sm)
    row.addWidget(label(text, "overline"), 1)
    if action is not None:
        row.addWidget(action)
    return row


class ServerOverviewPage(ServerPage):
    """Landing page of a server. Commands can be typed in the log's input row."""

    section = SERVER

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 history: UsageHistory = usage_history, parent: QWidget | None = None, *,
                 backups: Callable[[MinecraftServer], list[Backup]] = sm.list_backups) -> None:
        super().__init__(server, events, parent)
        self._history = history
        self._load_backups = backups
        s = TOKENS.spacing
        p = TOKENS.palette

        # ------------------------------------------------------- resources
        # Every tile opens the saved history too
        self.history_button = button(_("History"), "trend", variant="ghost")
        self.history_button.setToolTip(_("Stats history"))
        self.history_button.clicked.connect(self.show_history)
        stats_header = _card_title(_("LIVE STATS"), self.history_button)
        stats_header.setContentsMargins(0, 0, 0, 0)
        # Keep the title tight against its tiles: the page-level spacing would
        # otherwise leave a tall empty band above and below "LIVE STATS".
        stats_block = QVBoxLayout()
        stats_block.setContentsMargins(0, 0, 0, 0)
        stats_block.setSpacing(s.xs)
        stats_block.addLayout(stats_header)
        self.body.addLayout(stats_block)
        stats = QGridLayout()
        stats.setSpacing(s.sm)
        stats.setContentsMargins(0, 0, 0, s.xs)
        stats_block.addLayout(stats)
        self.ram_tile = StatTile("donut_large", _("RAM usage"), "MB", p.accent, row=True,
                                 clickable=True)
        self.cpu_tile = StatTile("memory", _("CPU usage"), "%", p.info, row=True,
                                 clickable=True)
        self.read_tile = StatTile("disk_read", _("Disk read"), "MB/s", p.warning, row=True,
                                  clickable=True)
        self.write_tile = StatTile("disk_write", _("Disk write"), "MB/s", p.dirt, row=True,
                                   clickable=True)
        self.players_tile = StatTile("players", _("Players"), color=p.text_muted, row=True,
                                     clickable=True)
        self.tps_tile = StatTile("trend", _("TPS"), "TPS", p.success, row=True, clickable=True)
        self.mspt_tile = StatTile("timer-outline", _("Tick"), "mspt", p.info, row=True, clickable=True)
        for tile in (self.players_tile, self.ram_tile, self.cpu_tile, self.read_tile,
                     self.write_tile, self.tps_tile, self.mspt_tile):
            tile.setToolTip(_("Stats history"))
            tile.clicked.connect(self.show_history)
        for column, tile in enumerate((self.players_tile, self.ram_tile, self.cpu_tile,
                                       self.read_tile, self.write_tile, self.tps_tile, self.mspt_tile)):
            stats.addWidget(tile, 0, column)
            stats.setColumnStretch(column, 1)

        content = QHBoxLayout()
        content.setSpacing(s.lg)

        # -------------------------------------------------------------- logs
        logs = QVBoxLayout()
        logs.setSpacing(s.sm)
        self.logs = ConsoleView(mcssettings.MAX_LOG_LINES)
        self.logs.command_submitted.connect(self._send_command)
        self.logs.set_suggestions(command_suggestions.suggestions(server))
        logs.addWidget(self.logs, 1)
        content.addLayout(logs, 1)

        # ------------------------------------------------------- side cards
        side = QVBoxLayout()
        side.setSpacing(s.md)
        side_widget = QWidget()
        side_widget.setFixedWidth(SIDE_WIDTH)
        side_widget.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)

        connection = Card(padding=s.md)
        connection.layout_.setSpacing(s.sm)
        connection.layout_.addLayout(_card_title(_("CONNECTION")))
        address_row = QHBoxLayout()
        address_row.setSpacing(s.sm)
        self.address_label = label("", "title")
        self.address_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        address_row.addWidget(self.address_label, 1)
        self.copy_button = icon_button("content-copy", _("Copy address"))
        self.copy_button.clicked.connect(self.copy_address)
        address_row.addWidget(self.copy_button)
        connection.layout_.addLayout(address_row)
        connection.layout_.addWidget(
            label(_("Players on your network join with this address."), "muted", wrap=True))
        connection.layout_.addWidget(separator())
        connection.layout_.addLayout(_card_title(_("CRAFTIP")))
        craftip_address_row = QHBoxLayout()
        craftip_address_row.setSpacing(s.sm)
        self.craftip_address_label = label("", "title")
        self.craftip_address_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        craftip_address_row.addWidget(self.craftip_address_label, 1)
        self.craftip_copy_button = icon_button("content-copy", _("Copy CraftIP address"))
        self.craftip_copy_button.clicked.connect(self.copy_craftip_address)
        craftip_address_row.addWidget(self.craftip_copy_button)
        connection.layout_.addLayout(craftip_address_row)
        self.craftip_status_label = label("", "muted", wrap=True)
        connection.layout_.addWidget(self.craftip_status_label)
        self.craftip_online_mode_label = label(
            _("Keep online mode on when the server is running for CraftIP."),
            "muted", wrap=True)
        connection.layout_.addWidget(self.craftip_online_mode_label)
        side.addWidget(connection)

        players_card = Card(padding=s.md)
        players_card.layout_.setSpacing(s.sm)
        self.players_title = label("", "overline")
        players_card.layout_.addWidget(self.players_title)
        self.player_list = PlayerList()
        players_card.layout_.addWidget(self.player_list)
        side.addWidget(players_card)

        backups_card = Card(padding=s.md)
        backups_card.layout_.setSpacing(s.sm)
        self.all_backups_button = button(_("All backups"), variant="ghost")
        self.all_backups_button.clicked.connect(lambda: self.go_to(BACKUPS))
        backups_card.layout_.addLayout(_card_title(_("BACKUPS"), self.all_backups_button))
        self.recent_backups = RecentBackups()
        backups_card.layout_.addWidget(self.recent_backups)
        backup_row = QHBoxLayout()
        backup_row.setSpacing(s.sm)
        self.backup_button = button(_("Back up now"), "archive-arrow-down-outline", tone="danger")
        self.backup_button.clicked.connect(
            lambda: backup_actions.back_up(self.server, [self.backup_button]))
        backup_row.addWidget(self.backup_button)
        self.policy_label = label("", "mono", wrap=True)
        backup_row.addWidget(self.policy_label, 1)
        backups_card.layout_.addLayout(backup_row)
        side.addWidget(backups_card)

        files_card = Card(padding=s.md)
        files_card.layout_.setSpacing(s.sm)
        self.configuration_button = button(_("Open"), variant="ghost")
        self.configuration_button.clicked.connect(lambda: self.go_to(CONFIGURATION))
        files_card.layout_.addLayout(_card_title(_("CONFIGURATION"), self.configuration_button))
        self._files_layout = QVBoxLayout()
        self._files_layout.setSpacing(2)
        files_card.layout_.addLayout(self._files_layout)
        self.file_buttons: dict[str, QWidget] = {}
        side.addWidget(files_card)
        side.addStretch(1)
        # The cards may need more height than the window has (players, several
        # config files): scroll instead of squeezing them
        self.side_scroll = QScrollArea()
        self.side_scroll.setObjectName("SideScroll")
        self.side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setStyleSheet(
            "QScrollArea#SideScroll, QScrollArea#SideScroll > QWidget > QWidget "
            "{ background: transparent; }")
        self.side_scroll.setWidget(side_widget)
        bar = self.side_scroll.verticalScrollBar().sizeHint().width()
        self.side_scroll.setFixedWidth(SIDE_WIDTH + bar + s.xs)
        self.side_scroll.setMinimumHeight(280)
        content.addWidget(self.side_scroll)
        self.body.addLayout(content, 1)

        # ----------------------------------------------------------- wiring
        self.logs.set_lines(filter_poll_lines(
            server.id, list(server.output), history=True))
        self.reload_backups()
        self.refresh()
        self.usage_timer = QTimer(self)
        self.usage_timer.setInterval(USAGE_INTERVAL_MS)
        self.usage_timer.timeout.connect(self._sample_usage)
        self.usage_timer.start()
        # TPS/tick are not part of the process stats: ask the server for them
        # periodically, translated to the command its own fork understands.
        self.tps_timer = QTimer(self)
        self.tps_timer.setInterval(TPS_POLL_MS)
        self.tps_timer.timeout.connect(self._poll_tps)
        self.tps_timer.start()
        # One early sample shortly after a start, without keeping a static
        # singleShot alive once the page is gone.
        self.tps_boot_timer = QTimer(self)
        self.tps_boot_timer.setSingleShot(True)
        self.tps_boot_timer.setInterval(3000)
        self.tps_boot_timer.timeout.connect(self._poll_tps)
        if self.server.state is ServerState.RUNNING:
            self.tps_boot_timer.start()
        self._sample_usage()

    # ----------------------------------------------------------------- state

    def refresh(self) -> None:
        super().refresh()
        self.logs.set_input_enabled(self.server.is_active)
        self.address_label.setText(sm.connection_address(self.server))
        self._refresh_craftip()
        reason = backup_actions.backup_block_reason(self.server)
        self.backup_button.setEnabled(reason is None)
        self.backup_button.setToolTip(reason or "")
        self.policy_label.setText(_("Automatic: {policy}", policy=_(
            sm.BACKUP_POLICY_LABELS[sm.effective_backup_policy(self.server)])))
        self._refresh_files()
        self._show_players(players.status(self.server.id))

    def _refresh_craftip(self) -> None:
        details = craftip.info(self.server)
        # The configured address stays visible and copyable even while the
        # server is off, so players can be invited before starting it.
        self.craftip_address_label.setText(details["address"] or _("Not generated yet"))
        self.craftip_copy_button.setEnabled(bool(details["address"]))
        if not details["server_online"]:
            text = _("Server not online. Start it before connecting.")
        elif not details["enabled"]:
            text = _("CraftIP tunnel disabled")
        elif details["state"] == "connected":
            clients = details["clients"]
            text = _("Connected ({count} players)", count=clients)
        elif details["state"] == "connecting":
            text = _("Connecting to the relay…")
        elif details["error"]:
            text = _("Error: {error}", error=details["error"])
        else:
            text = _("Waiting for the server to start")
        self.craftip_status_label.setText(text)

    def _show_players(self, status: players.PlayerStatus) -> None:
        running = self.server.state is ServerState.RUNNING
        self.player_list.set_status(status, running=running)
        if running and status.known:
            self.players_title.setText(_("PLAYERS ({count})", count=status.label()))
        else:
            self.players_title.setText(_("PLAYERS"))
        self.players_tile.set_text(status.label() if running else None,
                                   self._history.series(self.server.id, "players"))
        self.logs.set_suggestions(command_suggestions.suggestions(self.server))

    def show_history(self) -> StatsHistoryDialog:
        dialog = StatsHistoryDialog(self, self.server)
        dialog.open()
        return dialog

    def reload_backups(self) -> None:
        backups = self._load_backups(self.server)
        self.recent_backups.set_backups(backups)
        self.all_backups_button.setText(_("All backups ({count})", count=len(backups)))

    def _refresh_files(self) -> None:
        files = visible_config_files(self.server)
        if [f for f, _e in files] != list(self.file_buttons):
            while self._files_layout.count():
                item = self._files_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            self.file_buttons = {}
            for filename, _enabled in files:
                btn = button(config_file_label(filename), "edit_note", variant="ghost",
                             tooltip=filename)
                btn.setStyleSheet("text-align: left;")
                btn.clicked.connect(
                    lambda _c=False, f=filename: self.edit_file_requested.emit(self.server.id, f))
                self._files_layout.addWidget(btn)
                self.file_buttons[filename] = btn
        for filename, enabled in files:
            self.file_buttons[filename].setEnabled(enabled)

    def copy_address(self) -> None:
        QGuiApplication.clipboard().setText(self.address_label.text())
        manager = toasts()
        if manager is not None:
            manager.success(_("Address copied"))

    def copy_craftip_address(self) -> None:
        address = self.craftip_address_label.text()
        if not address:
            return
        QGuiApplication.clipboard().setText(address)
        manager = toasts()
        if manager is not None:
            manager.success(_("CraftIP address copied"))

    def _send_command(self, command: str) -> None:
        # "stop" is routed to stop_server (graceful, with SERVER_STOP_TIMEOUT)
        run_task(sm.send_command(self.server, command))

    # ----------------------------------------------------------------- hooks

    def on_state_changed(self, old: str, new: str) -> None:
        if new == ServerState.STARTING:
            self.logs.set_lines([])  # pymcsc clears its buffer on start
            self._history.reset(self.server.id)
        elif new == ServerState.RUNNING:
            # The server is still loading right after the state change: give it
            # a moment before asking for TPS.
            self.tps_boot_timer.start()
        elif new == ServerState.STOPPED:
            self._history.reset(self.server.id)
            self._sample_usage()

    def _poll_tps(self) -> None:
        """Ask the running server for TPS/mspt (Forge, Paper, spark, vanilla)."""
        if self.server.state is ServerState.RUNNING:
            # The reply is only used for the TPS/tick tiles: keep it out of the
            # console so the automatic poll doesn't look like command spam.
            mark_poll_requested(self.server.id)
            run_task(sm.send_command(self.server, "tps"), show_errors=False)

    def on_output(self, lines: list) -> None:
        lines = list(lines)
        self.logs.append_lines(filter_poll_lines(self.server.id, lines))
        tps = self._history.observe_output(self.server.id, lines)
        if tps is not None:
            mspt = self._history.latest_mspt(self.server.id)
            self.tps_tile.set_text(f"{tps:.1f} TPS", self._history.series(self.server.id, "tps"))
            if mspt is not None:
                self.mspt_tile.set_text(f"{mspt:.1f} mspt", self._history.series(self.server.id, "mspt"))
            else:
                # Approximate MSPT from TPS when only TPS is reported.
                approx = 1000.0 / tps if tps > 0 else 0.0
                self.mspt_tile.set_text(f"{approx:.1f} mspt", self._history.series(self.server.id, "mspt"))

    def on_backups_changed(self) -> None:
        self.reload_backups()

    def on_players_changed(self, status: players.PlayerStatus) -> None:
        self._show_players(status)

    def on_dispose(self) -> None:
        self.usage_timer.stop()
        self.tps_timer.stop()
        self.tps_boot_timer.stop()

    def _sample_usage(self) -> None:
        self._refresh_craftip()
        status = players.status(self.server.id)
        running = self.server.state is ServerState.RUNNING
        usage = self._history.sample(self.server, status.online if running else None)
        active = self.server.is_active
        sid = self.server.id
        h = self._history
        self.ram_tile.set_value(usage.ram_mb if active else None, h.series(sid, "ram_mb"))
        self.cpu_tile.set_value(usage.cpu_percent if active else None,
                                h.series(sid, "cpu_percent"))
        self.read_tile.set_value(usage.disk_read_mb if active else None,
                                 h.series(sid, "disk_read_mb"))
        self.write_tile.set_value(usage.disk_write_mb if active else None,
                                  h.series(sid, "disk_write_mb"))
        self.players_tile.set_text(status.label() if running else None,
                                   h.series(sid, "players"))
        tps = h.latest_tps(sid)
        mspt = h.latest_mspt(sid)
        self.tps_tile.set_text(f"{tps:.1f} TPS" if tps is not None else None, h.series(sid, "tps"))
        if mspt is not None:
            self.mspt_tile.set_text(f"{mspt:.1f} mspt", h.series(sid, "mspt"))
        elif tps is not None:
            self.mspt_tile.set_text(f"{(1000.0 / tps if tps > 0 else 0.0):.1f} mspt", h.series(sid, "mspt"))
        else:
            self.mspt_tile.set_text(None, h.series(sid, "mspt"))
