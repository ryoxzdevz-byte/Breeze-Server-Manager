"""Mod config: edit the settings files published by the installed mods."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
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

from mcsc_gui.core import mod_configs
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.config_files import config_file_title
from mcsc_gui.ui.navigator import MOD_CONFIG
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.tasks import run_blocking
from mcsc_gui.ui.theme.icons import icon
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import button, label
from mcsc_gui.ui.widgets.empty_state import EmptyState


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


class ModConfigRow(Card):
    """One editable mod config file, with the same Edit action as Configuration."""

    edit_requested = Signal(str)

    def __init__(self, entry: mod_configs.ModConfigEntry, filename: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.md)
        self.setObjectName("ModConfigRow")
        self.entry = entry
        self.filename = filename
        self.file_names = entry.files
        self.search_text = "\n".join(
            (entry.name, filename, config_file_title(filename))).casefold()
        s = TOKENS.spacing
        row = QHBoxLayout()
        row.setSpacing(s.md)
        icon_label = QLabel()
        icon_label.setPixmap(icon("file-cog-outline").pixmap(24, 24))
        icon_label.setFixedWidth(24)
        row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(label(config_file_title(filename), "title", wrap=True))
        texts.addWidget(label(filename, "mono", wrap=True))
        texts.addWidget(label(entry.name, "muted", wrap=True))
        row.addLayout(texts, 1)

        self.edit_button = button(_("Edit"), "edit_note", variant="primary")
        self.edit_button.setToolTip(_("Edit {file}", file=filename))
        self.edit_button.clicked.connect(lambda: self.edit_requested.emit(filename))
        row.addWidget(self.edit_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.layout_.addLayout(row)

    def current_file(self) -> str:
        return self.filename


class ServerModConfigPage(ServerPage):
    """Lists every mod config file and opens it in the editor with one click."""

    section = MOD_CONFIG

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        self.body.addWidget(label(
            _("Settings files published by the installed mods. They are read from "
              "the config and serverconfig folders."), "muted", wrap=True))

        toolbar = QHBoxLayout()
        toolbar.setSpacing(s.sm)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search mods"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", TOKENS.palette.text_muted),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self.search, 1)
        self.status = label("", "caption", wrap=True)
        toolbar.addWidget(self.status)
        self.body.addLayout(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("ModConfigScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        self._rows_layout = QVBoxLayout(content)
        # No default layout inset: the rows line up with the search field above
        # (and start a few pixels further left/up than the old grouped cards).
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(s.sm)
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        self.entries: list[mod_configs.ModConfigEntry] = []
        self.rows: list[ModConfigRow] = []
        self._all_rows: list[ModConfigRow] = []
        self._shown_entries: list[mod_configs.ModConfigEntry] | None = None
        self._empty_none: EmptyState | None = None
        self._empty_search: EmptyState | None = None
        self._ready = False
        self._loading = False
        # A warm cache can be shown immediately: the page never flashes the
        # "Loading" state or an empty list on later visits.
        cached = mod_configs.cached(self.server)
        if cached is not None:
            self._show_entries(cached)
        self.refresh()

    def refresh(self) -> None:
        super().refresh()
        # Server events refresh the page often; one discovery at a time is enough
        # and the cached result comes back almost instantly.
        if self._loading:
            return
        # Only show the loading line on the first load: refresh events (state,
        # busy) must not flash the status while the cached list is already here.
        if not self._ready:
            self.status.setText(_("Loading mod configs..."))
        self._loading = True
        run_blocking(mod_configs.discover, self.server,
                     on_success=self._show_entries,
                     on_error=self._load_failed, show_errors=False)

    def _load_failed(self, _error: Exception) -> None:
        self._loading = False

    def _show_entries(self, entries: list[mod_configs.ModConfigEntry]) -> None:
        self._loading = False
        self._ready = True
        self.entries = entries
        file_count = sum(len(entry.files) for entry in entries)
        if file_count == 1:
            self.status.setText(_("Config file"))
        elif file_count:
            self.status.setText(_("{count} config files", count=file_count))
        else:
            self.status.setText("")
        if entries != self._shown_entries:
            self._shown_entries = entries
            self._build_rows()
            return
        # Same discovery result (cache hit): keep the widgets, just re-filter.
        self._apply_filter()

    def _build_rows(self) -> None:
        """Create one row per config file once, then only toggle visibility on search."""
        # Build hidden: showing dozens of cards while they are still being sized
        # made the list flicker for a moment before settling.
        content = self.scroll.widget()
        if content is not None:
            content.setUpdatesEnabled(False)
        try:
            _clear_layout(self._rows_layout)
            self._all_rows = []
            for entry in self.entries:
                for filename in entry.files:
                    row = ModConfigRow(entry, filename)
                    row.edit_requested.connect(
                        lambda file, sid=self.server.id:
                        self.mod_config_requested.emit(sid, file))
                    self._all_rows.append(row)
                    self._rows_layout.addWidget(row)
            self._empty_none = EmptyState(
                "file-cog-outline", _("No mod configs found"),
                _("Start the server once so the installed mods generate their config files."))
            self._empty_none.setVisible(False)
            self._empty_search = EmptyState(
                "file-cog-outline", _("No mod config matches this search."))
            self._empty_search.setVisible(False)
            self._rows_layout.addWidget(self._empty_none)
            self._rows_layout.addWidget(self._empty_search)
            self._rows_layout.addStretch(1)
            self._apply_filter()
        finally:
            if content is not None:
                content.setUpdatesEnabled(True)

    def _apply_filter(self, *_args) -> None:
        if not self._ready:
            return
        query = self.search.text().strip().casefold()
        matches = [(row, not query or query in row.search_text)
                   for row in self._all_rows]
        for row, match in matches:
            row.setVisible(match)
        visible = [row for row, match in matches if match]
        self.rows = visible
        if self._empty_none is not None:
            self._empty_none.setVisible(not self._all_rows)
        if self._empty_search is not None:
            self._empty_search.setVisible(bool(self._all_rows) and not visible)
