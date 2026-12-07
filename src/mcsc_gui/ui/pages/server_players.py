"""Players page: whitelist, operators and bans in one place."""

from __future__ import annotations

import json
from collections.abc import Iterable
from hashlib import sha1
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcsc import MinecraftServer

from mcsc_gui.config import settings as mcssettings
from mcsc_gui.core import player_records, players
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.navigator import PLAYERS
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.tasks import run_blocking, run_task
from mcsc_gui.ui.theme.icons import icon
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import button, label
from mcsc_gui.ui.widgets.empty_state import EmptyState


def clear_layout(layout) -> None:
    """Remove every widget/layout from ``layout`` immediately."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            clear_layout(child)
            child.deleteLater()


# Crafatar accepts UUIDs only. Resolve names that are not in any local JSON
# (a player who joined but has no usercache entry) through Mojang's public API.
UUID_LOOKUP = "https://api.minecraftservices.com/minecraft/profile/lookup/name/{name}"
_UUID_CACHE: dict[str, str] = {}


def short_uuid(uuid: str) -> str:
    """Compact UUID shown as a hint; the full value stays in the tooltip."""
    return f"{uuid[:8]}…" if len(uuid) > 8 else uuid


def presence(record: player_records.PlayerRecord, status) -> str:
    """ONLINE / OFFLINE / UNKNOWN for a record and the latest tracker status.

    A partial (ping sample) or unavailable status can only confirm the names it
    contains: everyone else stays UNKNOWN instead of being marked offline.
    """
    names = {str(name).strip().casefold() for name in status.names}
    if record.name.casefold() in names:
        return _("ONLINE")
    if status.online is not None and not status.partial and status.source == "query":
        return _("OFFLINE")
    return _("UNKNOWN")


def status_count(status) -> str:
    """Text of the online count in the status card."""
    return _("Online: {count}", count=status.label())


def status_hint(status) -> str:
    """Where the online information comes from."""
    if status.source == "query" and not status.partial:
        return _("Full player list from Query")
    if status.source == "status" or status.partial:
        return _("Partial player list from the status ping")
    if status.known:
        return _("Online count only")
    return _("Player tracking is unavailable while the server is stopped")


def _avatar_cache_file(record: player_records.PlayerRecord) -> Path | None:
    """Stable disk cache for a face, keyed by UUID (or name when unknown)."""
    key = (record.uuid or record.name or "").strip().casefold()
    if not key:
        return None
    folder = Path(mcssettings.DATA_DIR_PATH) / "avatars"
    return folder / f"{sha1(key.encode('utf-8')).hexdigest()}.png"


def _heads_url(name: str) -> str | None:
    """Second face provider (accepts names) used when Crafatar fails."""
    name = (name or "").strip()
    if not name:
        return None
    return f"https://mc-heads.net/avatar/{quote(name, safe='')}/64"


class PlayerAvatar(QLabel):
    """Crafatar face with a neutral themed fallback (the icon in ``icon("player")``)."""

    SIZE = 56

    def __init__(self, record: player_records.PlayerRecord,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PlayerAvatar")
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPixmap(icon("player").pixmap(self.SIZE, self.SIZE))
        self._cache_file = _avatar_cache_file(record)
        self._show_cached_face()
        self._fallback_url = _heads_url(record.name)
        self._fallback_used = False
        self._manager: QNetworkAccessManager | None = None
        self._lookup_reply: QNetworkReply | None = None
        self._avatar_reply: QNetworkReply | None = None
        self._replies: list[QNetworkReply] = []
        if record.avatar_url:
            self._request_avatar(record.avatar_url)
        elif record.name:
            cached = _UUID_CACHE.get(record.name.casefold())
            if cached:
                self._request_avatar(player_records.avatar_url(cached) or "")
            else:
                self._lookup(record.name)

    def _show_cached_face(self) -> None:
        """Paint the last downloaded face immediately, before the network reply."""
        path = self._cache_file
        if path is None or not path.is_file():
            return
        face = QPixmap(str(path))
        if face.isNull():
            return
        self.setPixmap(face.scaled(
            self.SIZE, self.SIZE, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def _save_cached_face(self, image: QImage) -> None:
        path = self._cache_file
        # Tiny test/stub payloads are not real faces: don't poison the cache.
        if path is None or image.width() < 16 or image.height() < 16:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            image.save(str(path), "PNG")
        except (OSError, RuntimeError):
            pass

    def _get(self, url: str) -> QNetworkReply | None:
        if not url:
            return None
        if self._manager is None:
            self._manager = QNetworkAccessManager(self)
            self._manager.finished.connect(self._loaded)
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader,
                          QByteArray(b"Breeze"))
        reply = self._manager.get(request)
        self._replies.append(reply)
        return reply

    def _lookup(self, name: str) -> None:
        self._lookup_reply = self._get(UUID_LOOKUP.format(name=quote(name, safe="")))

    def _request_avatar(self, url: str) -> None:
        self._avatar_reply = self._get(url)

    def _loaded(self, reply: QNetworkReply | None) -> None:
        if reply is None or reply not in self._replies:
            return
        try:
            if reply is self._lookup_reply:
                self._lookup_reply = None
                if reply.error() == QNetworkReply.NetworkError.NoError:
                    payload = json.loads(bytes(reply.readAll()).decode("utf-8"))
                    uuid = str(payload.get("id") or "")
                    name = str(payload.get("name") or "").casefold()
                    if uuid:
                        if name:
                            _UUID_CACHE[name] = uuid
                        self._request_avatar(player_records.avatar_url(uuid) or "")
                return
            if reply is not self._avatar_reply:
                return
            self._avatar_reply = None
            if reply.error() != QNetworkReply.NetworkError.NoError:
                fallback = self._fallback_url
                if fallback and not self._fallback_used:
                    self._fallback_used = True
                    self._fallback_url = None
                    self._request_avatar(fallback)
                return
            image = QImage.fromData(reply.readAll())
            if image.isNull():
                return
            self._save_cached_face(image)
            self.setPixmap(QPixmap.fromImage(image).scaled(
                self.SIZE, self.SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        except (RuntimeError, AttributeError, TypeError, ValueError, UnicodeDecodeError):
            return  # the reply/page was destroyed, or the payload was not JSON
        finally:
            try:
                reply.deleteLater()
            except (RuntimeError, AttributeError):
                pass

    def cancel(self) -> None:
        """Disconnect and abort every in-flight request before the widget dies."""
        manager, replies = self._manager, self._replies
        self._manager = None
        self._replies = []
        self._lookup_reply = None
        self._avatar_reply = None
        if manager is not None:
            try:
                manager.finished.disconnect(self._loaded)
            except (RuntimeError, TypeError):
                pass
        for reply in replies:
            try:
                reply.abort()
                reply.deleteLater()
            except (RuntimeError, AttributeError):
                pass

    def on_dispose(self) -> None:  # noqa: N802 - Qt-style name for parity
        self.cancel()


class PlayerCard(Card):
    """One player: face, presence badge, role chips and quick actions."""

    def __init__(self, record: player_records.PlayerRecord, state: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.md)
        self.setObjectName("PlayerCard")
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

        chips = QHBoxLayout()
        chips.setSpacing(s.xs)
        if record.op:
            chips.addWidget(label(_("OP"), "caption"))
        if record.whitelisted:
            chips.addWidget(label(_("Whitelisted"), "caption"))
        if record.banned:
            chips.addWidget(label(_("Banned"), "caption"))
        if record.uuid:
            hint = label(_("UUID: {uuid}", uuid=short_uuid(record.uuid)), "caption")
            hint.setToolTip(record.uuid)
            chips.addWidget(hint)
        chips.addStretch(1)
        texts.addLayout(chips)

        buttons = QHBoxLayout()
        buttons.setSpacing(s.xs)
        self.op_button = button(_("Grant OP"), "add_circle")
        self.ban_button = button(_("Ban"), "warning")
        self.ban_ip_button = button(_("Ban IP"), "warning")
        self.ban_ip_button.setToolTip(_(
            "While the server is online, ban-ip uses the player's current IP. "
            "When it is offline, type the IP in the field above."))
        buttons.addWidget(self.op_button)
        buttons.addWidget(self.ban_button)
        buttons.addWidget(self.ban_ip_button)
        buttons.addStretch(1)
        texts.addLayout(buttons)

        row.addLayout(texts, 1)
        self.layout_.addLayout(row)


class ServerPlayersPage(ServerPage):
    """Whitelist, operators and bans of one server."""

    section = PLAYERS

    def page_title(self) -> str:
        return f"{self.server.name} · {_('Players')}"

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        self._status = players.status(server.id)
        self._avatars: list[PlayerAvatar] = []
        self.cards: dict[str, PlayerCard] = {}

        self.body.addWidget(label(_(
            "Manage who can join this server. Changes are saved while it is stopped."),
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
        self.whitelist_name = QLineEdit()
        self.whitelist_name.setPlaceholderText(_("Player name"))
        self.whitelist_name.setAccessibleName(_("Player name"))
        self.whitelist_name.setClearButtonEnabled(True)
        self.whitelist_name.returnPressed.connect(self.add_whitelist_player)
        self.add_button = button(_("Add to whitelist"), "add", variant="primary")
        self.add_button.clicked.connect(self.add_whitelist_player)
        form.addWidget(self.whitelist_name, 1)
        form.addWidget(self.add_button)
        self.body.addLayout(form)

        options = QHBoxLayout()
        options.setSpacing(s.sm)
        self.ip_edit = QLineEdit()
        self.ip_edit.setPlaceholderText(_("IP address for Ban IP"))
        self.ip_edit.setAccessibleName(_("IP address for Ban IP"))
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText(_("Ban reason (optional)"))
        self.reason_edit.setAccessibleName(_("Ban reason (optional)"))
        options.addWidget(self.ip_edit, 1)
        options.addWidget(self.reason_edit, 1)
        self.body.addLayout(options)

        self.status = label("", "muted", wrap=True)
        self.body.addWidget(self.status)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("PlayersScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea#PlayersScroll, QScrollArea#PlayersScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        self.cards_layout = QVBoxLayout(content)
        self.cards_layout.setSpacing(s.sm)
        self.cards_layout.addWidget(EmptyState(
            "players", _("No players yet"),
            _("Players who joined or appear in the server lists will show up here.")))
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        self.refresh()

    # ------------------------------------------------------------- status

    def _update_status(self) -> None:
        self.count_label.setText(status_count(self._status))
        self.source_label.setText(status_hint(self._status))

    def on_players_changed(self, status) -> None:
        self._status = status
        self._update_status()
        self.refresh()

    def refresh(self) -> None:
        super().refresh()
        names = tuple(self._status.names)
        run_blocking(player_records.list_players, self.server, names,
                     on_success=self._show_players)

    # -------------------------------------------------------------- cards

    def _show_players(self, records: list[player_records.PlayerRecord]) -> None:
        for avatar in self._avatars:
            avatar.cancel()
        self._avatars.clear()
        clear_layout(self.cards_layout)
        self.cards.clear()
        if not records:
            self.cards_layout.addWidget(EmptyState(
                "players", _("No players yet"),
                _("Players who joined or appear in the server lists will show up here.")))
            return
        for record in records:
            state = presence(record, self._status)
            card = PlayerCard(record, state)
            is_op = record.op
            card.op_button.setText(_("Revoke OP") if is_op else _("Grant OP"))
            card.op_button.clicked.connect(
                lambda _checked=False, n=record.name, a=("revoke_op" if is_op
                                                         else "grant_op"):
                self._action(a, n, message=_("Saved operator list for {name}", name=n)))
            card.ban_button.clicked.connect(
                lambda _checked=False, n=record.name: self._ban_player(n))
            card.ban_ip_button.clicked.connect(
                lambda _checked=False, player=record: self._ban_ip(player))
            self.cards[record.name] = card
            self.cards_layout.addWidget(card)
            self._avatars.append(card.avatar)
        self.cards_layout.addStretch(1)

    # ------------------------------------------------------------ actions

    def add_whitelist_player(self) -> None:
        name = self.whitelist_name.text().strip()
        if not name:
            self.status.setText(_("Enter a player name"))
            return
        self._action("add_whitelist", name, fields=(self.whitelist_name,),
                     message=_("Added {name} to the whitelist", name=name))

    def _ban_player(self, name: str) -> None:
        self._action("ban_player", name, self.reason_edit.text().strip(),
                     fields=(self.reason_edit,),
                     message=_("Banned {name}", name=name))

    def _ban_ip(self, record: player_records.PlayerRecord) -> None:
        if player_records.is_active(self.server):
            target = record.name  # vanilla resolves the name to the current IP
        else:
            target = self.ip_edit.text().strip()
            if not target:
                self.status.setText(_("Enter an IP address to ban this player's IP"))
                return
        self._action("ban_ip", target, self.reason_edit.text().strip(),
                     fields=(self.ip_edit, self.reason_edit),
                     message=_("Banned the IP of {name}", name=record.name))

    def _action(self, action: str, value: str, reason: str = "", *,
                fields: Iterable[QLineEdit] = (), message: str = "") -> None:
        self.status.setText(_("Working..."))

        def done(_result) -> None:
            for field in fields:
                field.clear()
            self.status.setText(message or _("Saved."))
            self.refresh()

        run_task(player_records.run_player_action(self.server, action, value, reason),
                 on_success=done, on_error=self._on_error,
                 disable=[self.add_button])

    def _on_error(self, error: Exception) -> None:
        self.status.setText(str(error))

    def on_dispose(self) -> None:
        for avatar in self._avatars:
            avatar.cancel()
        self._avatars.clear()
        self.cards.clear()
