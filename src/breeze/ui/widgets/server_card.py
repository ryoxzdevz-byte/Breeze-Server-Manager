"""Dashboard card of a server: name, type/version, state, Start/Stop and a context menu."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QContextMenuEvent, QGuiApplication, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from breeze_core import MinecraftServer, ServerState

from breeze.core import craftip, players
from breeze.core import server_manager as sm
from breeze.core.translations import translate as _
from breeze.ui.theme.icons import ICON_SIZE, icon
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.card import Card
from breeze.ui.widgets.common import button, label, set_prop
from breeze.ui.widgets.context_menu import ContextMenu
from breeze.ui.widgets.lifecycle import sync_lifecycle_buttons
from breeze.ui.widgets.status_badge import StatusBadge


logger = logging.getLogger(__name__)


class ServerCard(Card):
    open_requested = Signal(str)  # server_id
    start_requested = Signal(str)
    restart_requested = Signal(str)
    stop_requested = Signal(str)
    edit_requested = Signal(str)
    clone_requested = Signal(str)
    delete_requested = Signal(str)

    MIN_WIDTH = 300

    def __init__(self, server: MinecraftServer, parent: QWidget | None = None) -> None:
        super().__init__(parent, clickable=True, padding=TOKENS.spacing.lg - 2)
        self.server = server
        self._menu: QMenu | None = None
        self.setMinimumWidth(self.MIN_WIDTH)
        self.layout_.setSpacing(TOKENS.spacing.sm)
        self.clicked.connect(lambda: self.open_requested.emit(self.server.id))

        # A quiet preview band: the server icon when the folder has one, with a
        # dark shade under the software/version line.
        self.preview = QFrame(self)
        self.preview.setObjectName("CardPreview")
        self.preview.setFixedHeight(84)
        preview_layout = QVBoxLayout(self.preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(0)
        self.preview_image = QLabel(self.preview)
        self.preview_image.setObjectName("CardPreviewImage")
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_layout.addWidget(self.preview_image, 1)
        self.preview_caption = label("", "muted")
        self.preview_caption.setObjectName("CardPreviewCaption")
        preview_layout.addWidget(self.preview_caption)
        self.layout_.addWidget(self.preview)

        top = QHBoxLayout()
        top.setSpacing(TOKENS.spacing.sm)
        self.monogram = QLabel(self)
        self.monogram.setObjectName("CardMonogram")
        self.monogram.setFixedSize(34, 34)
        self.monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.monogram, 0, Qt.AlignmentFlag.AlignVCenter)
        self.name_label = label("", "title")
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        top.addWidget(self.name_label, 1)
        self.auto_start_icon = label()
        self.auto_start_icon.setPixmap(
            icon("auto_start", TOKENS.palette.text_muted).pixmap(ICON_SIZE))
        self.auto_start_icon.setToolTip(_("Starts automatically when the app opens"))
        top.addWidget(self.auto_start_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self.badge = StatusBadge(server.state)
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.layout_.addLayout(top)

        self.details_label = label("", "mono")
        self.layout_.addWidget(self.details_label)

        # CraftIP address in front: one click copies the join address players
        # actually type, whether that is a CraftIP name or the LAN address.
        self._address = ""
        self.address_button = button("", "content_copy", variant="ghost")
        self.address_button.setObjectName("CardAddress")
        self.address_button.setToolTip(_("Copy the join address"))
        self.address_button.clicked.connect(self.copy_address)
        self.layout_.addWidget(self.address_button)

        # Online players, only while the server is running
        self.players_chip = QWidget()
        chip = QHBoxLayout(self.players_chip)
        chip.setContentsMargins(0, 0, 0, 0)
        chip.setSpacing(TOKENS.spacing.xs)
        players_icon = label()
        players_icon.setPixmap(icon("players", TOKENS.palette.text_muted).pixmap(ICON_SIZE))
        chip.addWidget(players_icon)
        self.players_label = label("", "muted")
        chip.addWidget(self.players_label)
        chip.addStretch(1)
        self.layout_.addWidget(self.players_chip)
        self.layout_.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(TOKENS.spacing.sm)
        self.start_button = button(_("Start"), "play_arrow", variant="primary")
        self.restart_button = button(_("Restart"), "restart")
        self.stop_button = button(_("Stop"), "stop", variant="secondary", tone="danger")
        self.start_button.clicked.connect(lambda: self.start_requested.emit(self.server.id))
        self.restart_button.clicked.connect(lambda: self.restart_requested.emit(self.server.id))
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self.server.id))
        actions.addWidget(self.start_button)
        actions.addWidget(self.restart_button)
        actions.addWidget(self.stop_button)
        actions.addStretch(1)
        self.layout_.addLayout(actions)

        self.refresh()

    def refresh(self) -> None:
        """Re-read name, state and button availability from the server."""
        config = self.server.config
        self.name_label.setText(config.name)
        self.name_label.setToolTip(self.server.id)
        self.monogram.setText(_initials(config.name))
        self.monogram.setToolTip(config.name)
        self.details_label.setText(
            f"{config.server_type.label} · {config.version} · {config.ram_gb} GB RAM"
        )
        self.preview_caption.setText(
            f"{config.server_type.label.upper()}  /  {config.version}")
        self._show_preview()
        self._address = (craftip.address(self.server)
                         or sm.connection_address(self.server))
        self.address_button.setText(self._address)
        self.badge.set_state(self.server.state)
        self.badge.set_activity(sm.activity_label(self.server))
        self.auto_start_icon.setVisible(sm.server_auto_start(self.server))
        sync_lifecycle_buttons(self.server, self.start_button,
                               self.restart_button, self.stop_button)
        set_prop(self, "state", str(self.server.state))
        self.set_players(players.status(self.server.id))

    def _show_preview(self) -> None:
        """The server icon if the folder has one, otherwise a quiet world glyph."""
        root = self.server.config.path
        if root is not None:
            for name in ("server-icon.png", "icon.png"):
                candidate = Path(root) / name
                if candidate.is_file():
                    pixmap = QPixmap(str(candidate))
                    if not pixmap.isNull():
                        self.preview_image.setPixmap(pixmap.scaled(
                            168, 76,
                            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation))
                        return
        self.preview_image.setPixmap(
            icon("earth", TOKENS.palette.text_disabled).pixmap(30))

    def copy_address(self) -> None:
        """Copy the join address from the card."""
        if self._address:
            QGuiApplication.clipboard().setText(self._address)

    def set_players(self, status: players.PlayerStatus) -> None:
        """Show the online players (hidden unless the server is running)."""
        running = self.server.state is ServerState.RUNNING
        self.players_chip.setVisible(running)
        text = _("{count} players", count=status.label())
        self.players_label.setText(text)
        self.players_chip.setToolTip(", ".join(status.names) if status.names else "")
        name = f"{self.server.config.name}, {self.badge.text}"
        self.setAccessibleName(f"{name}, {text}" if running else name)

    # ---------------------------------------------------------- context menu

    def build_menu(self) -> ContextMenu:
        """Edit / Clone / Delete menu, enabled from the server's current state."""
        menu = ContextMenu(self)
        menu.setToolTipsVisible(True)
        server_id = self.server.id
        edit = menu.add_action(_("Edit"), "edit")
        edit.triggered.connect(lambda: self.edit_requested.emit(server_id))
        restart = menu.add_action(_("Restart"), "restart")
        restart.triggered.connect(lambda: self.restart_requested.emit(server_id))
        restart.setEnabled(sm.can_restart(self.server))
        clone = menu.add_action(_("Clone"), "content_copy")
        clone.triggered.connect(lambda: self.clone_requested.emit(server_id))
        auto_start = menu.add_action(_("Start when the app opens"), "auto_start")
        auto_start.setCheckable(True)
        auto_start.setChecked(sm.server_auto_start(self.server))
        auto_start.toggled.connect(self.set_auto_start)
        menu.addSeparator()
        delete = menu.add_danger_action(_("Delete"), "delete")
        delete.triggered.connect(lambda: self.delete_requested.emit(server_id))
        for action, reason in ((clone, sm.clone_block_reason(self.server)),
                               (delete, sm.delete_block_reason(self.server))):
            action.setEnabled(reason is None)
            action.setToolTip(reason or "")
        return menu

    def set_auto_start(self, enabled: bool) -> None:
        """Turn auto start on/off from the menu (the card refreshes on server_updated)."""
        try:
            sm.set_server_auto_start(self.server, enabled)
        except OSError:
            logger.exception("Can't save the auto start preference")

    @property
    def menu(self) -> QMenu | None:
        """The open context menu, ``None`` if it's closed."""
        return self._menu

    def show_menu(self, global_pos: QPoint | None = None) -> QMenu:
        """Open the context menu at ``global_pos`` (below the card's title by default)."""
        if self._menu is not None:  # e.g. Shift+F10 also arrives as a context menu event
            return self._menu
        menu = self.build_menu()
        self._menu = menu

        def closed() -> None:
            self._menu = None
            menu.deleteLater()  # after ``triggered``: deleteLater runs in the event loop

        menu.aboutToHide.connect(closed)
        if global_pos is None:
            anchor = QPoint(TOKENS.spacing.lg, self.name_label.geometry().bottom())
            global_pos = self.mapToGlobal(anchor)
        menu.popup(global_pos)
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt API
        # Mouse: at the cursor. Keyboard (Menu key, Shift+F10): anchored to the card.
        if event.reason() == QContextMenuEvent.Reason.Mouse:
            self.show_menu(event.globalPos())
        else:
            self.show_menu()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        shift_f10 = (event.key() == Qt.Key.Key_F10
                     and event.modifiers() == Qt.KeyboardModifier.ShiftModifier)
        if shift_f10 or event.key() == Qt.Key.Key_Menu:
            self.show_menu()
            event.accept()
            return
        super().keyPressEvent(event)


def _initials(name: str) -> str:
    """One or two initials for the card monogram (never empty)."""
    words = [word for word in name.split() if word]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()
