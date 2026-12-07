"""Whitelist page: the players allowed to join this server."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcsc import MinecraftServer

from mcsc_gui.core import player_records, players
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.navigator import WHITELIST
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.pages.server_players import (
    PlayerAvatar,
    clear_layout,
    presence,
    status_count,
    status_hint,
)
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.tasks import run_blocking, run_task
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import button, label
from mcsc_gui.ui.widgets.empty_state import EmptyState


class WhitelistRow(Card):
    """One whitelisted player: face, name, presence and a remove button."""

    def __init__(self, record: player_records.PlayerRecord, state: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.md)
        self.setObjectName("WhitelistRow")
        self.record = record
        s = TOKENS.spacing
        row = QHBoxLayout()
        row.setSpacing(s.md)
        self.avatar = PlayerAvatar(record)
        row.addWidget(self.avatar, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(s.xs)
        head = QHBoxLayout()
        head.setSpacing(s.sm)
        head.addWidget(label(record.name, "title"))
        self.badge = label(state, "overline")
        self.badge.setObjectName("PresenceBadge")
        head.addWidget(self.badge)
        head.addStretch(1)
        texts.addLayout(head)
        if record.uuid:
            texts.addWidget(label(_("Known player"), "caption"))
        row.addLayout(texts, 1)
        self.remove_button = button(_("Remove"), "delete", variant="danger")
        row.addWidget(self.remove_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.layout_.addLayout(row)


class ServerWhitelistPage(ServerPage):
    """Add and remove the players on the server whitelist."""

    section = WHITELIST

    def page_title(self) -> str:
        return f"{self.server.name} · {_('Whitelist')}"

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        self._status = players.status(server.id)
        self._avatars: list[PlayerAvatar] = []
        self.rows: dict[str, WhitelistRow] = {}

        self.body.addWidget(label(_(
            "Only these players can join while the whitelist is enabled."),
            "muted", wrap=True))

        summary = Card(padding=s.md)
        summary_row = QHBoxLayout()
        summary_row.setSpacing(s.md)
        self.count_label = label(status_count(self._status), "title")
        self.source_label = label(status_hint(self._status), "caption", wrap=True)
        summary_row.addWidget(self.count_label)
        summary_row.addWidget(self.source_label, 1)
        summary.layout_.addLayout(summary_row)
        self.body.addWidget(summary)

        form = QHBoxLayout()
        form.setSpacing(s.sm)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(_("Player name"))
        self.name_edit.setAccessibleName(_("Player name"))
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.returnPressed.connect(self.add_player)
        self.add_button = button(_("Add to whitelist"), "add", variant="primary")
        self.add_button.clicked.connect(self.add_player)
        form.addWidget(self.name_edit, 1)
        form.addWidget(self.add_button)
        self.body.addLayout(form)

        self.status = label("", "muted", wrap=True)
        self.body.addWidget(self.status)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("WhitelistScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea#WhitelistScroll, QScrollArea#WhitelistScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        self.rows_layout = QVBoxLayout(content)
        self.rows_layout.setSpacing(s.sm)
        self.rows_layout.addWidget(EmptyState(
            "players", _("Nobody is whitelisted"),
            _("Add a player above to let them join this server.")))
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        self.refresh()

    # ------------------------------------------------------------- status

    def on_players_changed(self, status) -> None:
        self._status = status
        self.refresh()

    def refresh(self) -> None:
        super().refresh()
        run_blocking(player_records.list_players, self.server, tuple(self._status.names),
                     on_success=self._show_players)

    # -------------------------------------------------------------- rows

    def _show_players(self, records: list[player_records.PlayerRecord]) -> None:
        whitelisted = [record for record in records if record.whitelisted]
        for avatar in self._avatars:
            avatar.cancel()
        self._avatars.clear()
        clear_layout(self.rows_layout)
        self.rows.clear()
        if not whitelisted:
            self.rows_layout.addWidget(EmptyState(
                "players", _("Nobody is whitelisted"),
                _("Add a player above to let them join this server.")))
            return
        for record in whitelisted:
            row = WhitelistRow(record, presence(record, self._status))
            row.remove_button.clicked.connect(
                lambda _checked=False, n=record.name: self._remove(n))
            self.rows[record.name] = row
            self.rows_layout.addWidget(row)
            self._avatars.append(row.avatar)
        self.rows_layout.addStretch(1)

    # ------------------------------------------------------------ actions

    def add_player(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.status.setText(_("Enter a player name"))
            return
        self._run("add_whitelist", name, fields=(self.name_edit,),
                  message=_("Added {name} to the whitelist", name=name))

    def _remove(self, name: str) -> None:
        self._run("remove_whitelist", name,
                  message=_("Removed {name} from the whitelist", name=name))

    def _run(self, action: str, value: str, *, fields=(),
             message: str = "") -> None:
        self.status.setText(_("Working..."))

        def done(_result) -> None:
            for field in fields:
                field.clear()
            self.status.setText(message or _("Saved."))
            self.refresh()

        run_task(player_records.run_player_action(self.server, action, value),
                 on_success=done, on_error=self._on_error, disable=[self.add_button])

    def _on_error(self, error: Exception) -> None:
        self.status.setText(str(error))

    def on_dispose(self) -> None:
        for avatar in self._avatars:
            avatar.cancel()
        self._avatars.clear()
        self.rows.clear()
