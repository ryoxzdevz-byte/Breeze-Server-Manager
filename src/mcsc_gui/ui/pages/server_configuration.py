"""Server configuration: the editable config files, each opening the editor."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcsc import MinecraftServer

from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.config_files import config_file_title, visible_config_files
from mcsc_gui.ui.navigator import CONFIGURATION
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.theme.icons import icon
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import button, label


class ConfigFileRow(Card):
    def __init__(self, filename: str, parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.md)
        self.filename = filename
        row = QHBoxLayout()
        row.setSpacing(TOKENS.spacing.md)
        icon_label = QLabel()
        icon_label.setPixmap(icon("file-cog-outline").pixmap(24, 24))
        icon_label.setFixedWidth(24)
        row.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title_label = label(config_file_title(filename), "title", wrap=True)
        self.filename_label = label(filename, "mono", wrap=True)
        self.hint_label = label(
            _("Created when the server starts for the first time"), "muted", wrap=True)
        texts.addWidget(self.title_label)
        texts.addWidget(self.filename_label)
        texts.addWidget(self.hint_label)
        row.addLayout(texts, 1)
        self.edit_button = button(_("Edit"), "edit_note", variant="primary")
        row.addWidget(self.edit_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.layout_.addLayout(row)

    def set_available(self, available: bool) -> None:
        self.edit_button.setEnabled(available)
        self.hint_label.setVisible(not available)


class ServerConfigurationPage(ServerPage):
    section = CONFIGURATION

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        self.body.addWidget(label(
            _("The files that configure the server. Changes apply at the next start."),
            "muted", wrap=True))
        # Many config files (or a small window) must scroll, not overlap the
        # header or squeeze the rows: same transparent scroll area as the other
        # long pages.
        self.scroll = QScrollArea()
        self.scroll.setObjectName("ConfigurationScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea#ConfigurationScroll, QScrollArea#ConfigurationScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        self._rows_layout = QVBoxLayout(content)
        self._rows_layout.setSpacing(TOKENS.spacing.md)
        self._rows_layout.addStretch(1)  # always the last item; rows go before it
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)
        self.rows: dict[str, ConfigFileRow] = {}
        self.refresh()

    def _add_row(self, row: ConfigFileRow) -> None:
        """Insert a row above the trailing stretch, never after it."""
        self._rows_layout.insertWidget(self._rows_layout.count() - 1, row)

    def refresh(self) -> None:
        super().refresh()
        files = visible_config_files(self.server, include_missing=True)
        if [f for f, _e in files] != list(self.rows):
            for row in self.rows.values():
                self._rows_layout.removeWidget(row)
                row.deleteLater()
            self.rows = {}
            for filename, _enabled in files:
                row = ConfigFileRow(filename)
                row.edit_button.clicked.connect(
                    lambda _c=False, f=filename: self.edit_file_requested.emit(self.server.id, f))
                self._add_row(row)
                self.rows[filename] = row
        for filename, enabled in files:
            self.rows[filename].set_available(enabled)
