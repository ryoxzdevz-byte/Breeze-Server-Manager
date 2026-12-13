"""Log browser: every Breeze and Minecraft log, or one server's logs only."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from breeze.config.settings import LOG_DIR_PATH
from breeze.core import logs
from breeze.core import server_manager as sm
from breeze.core.os_utils import open_file_explorer
from breeze.core.translations import translate as _
from breeze.ui.tasks import run_blocking
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.card import Card
from breeze.ui.widgets.common import button, label, set_prop
from breeze.ui.widgets.console import ConsoleView
from breeze.ui.widgets.empty_state import EmptyState
from breeze.ui.widgets.overlay_dialog import MessageDialog
from breeze.ui.widgets.penguin import sweep_from


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


class LogsPage(QWidget):
    """A list of log files (newest first) and a read-only, newest-first viewer."""

    def __init__(self, parent: QWidget | None = None, *, servers=None,
                 log_dir: str | Path | None = None,
                 list_files: Callable[[], list[logs.LogFile]] | None = None,
                 folder: str | Path | None = None,
                 show_heading: bool = True,
                 empty_hint: str | None = None) -> None:
        super().__init__(parent)
        embedded = not show_heading
        self.setObjectName("LogsBrowser" if embedded else "Page")
        self._servers = servers
        self._log_dir = log_dir
        self._list_files = list_files or (
            lambda: logs.list_log_files(
                self._servers if self._servers is not None else sm.get_servers(),
                log_dir=log_dir))
        self._folder = Path(folder or log_dir or LOG_DIR_PATH)
        self._empty_hint = empty_hint or _("Start a server to create a Minecraft log.")
        s = TOKENS.spacing

        root = QVBoxLayout(self)
        if embedded:
            # The parent page already has its padding: adding it again pushed
            # the file list and the log text far from the page header.
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(s.md)
        else:
            root.setContentsMargins(TOKENS.page_padding_x, TOKENS.page_padding_y,
                                    TOKENS.page_padding_x, TOKENS.page_padding_y)
            root.setSpacing(s.lg)
        if show_heading:
            root.addWidget(label(_("ACTIVITY"), "overline"))
            root.addWidget(label(_("Logs"), "display"))
            root.addWidget(label(_("All logs, newest first."), "muted", wrap=True))

        toolbar_frame = QFrame()
        toolbar_frame.setObjectName("LogsToolbar")
        toolbar = QHBoxLayout(toolbar_frame)
        toolbar.setContentsMargins(s.sm, s.xs, s.sm, s.xs)
        toolbar.setSpacing(s.sm)
        self.refresh_button = button(_("Refresh"), "restart", variant="ghost")
        self.refresh_button.clicked.connect(self.refresh)
        toolbar.addWidget(self.refresh_button)
        self.latest_button = button(_("Latest"), tooltip=_("Jump to the newest log"),
                                    variant="ghost")
        self.latest_button.clicked.connect(self._show_latest)
        toolbar.addWidget(self.latest_button)
        self.folder_button = button(_("Open folder"), "folder", variant="ghost")
        self.folder_button.clicked.connect(self._open_folder)
        toolbar.addWidget(self.folder_button)
        self.delete_button = button(_("Delete file"), "delete", variant="ghost",
                                    tone="danger")
        self.delete_button.setObjectName("DeleteLogButton")
        self.delete_button.clicked.connect(self._delete_selected)
        toolbar.addWidget(self.delete_button)
        toolbar.addStretch(1)
        self.count_label = label("", "caption")
        toolbar.addWidget(self.count_label)
        root.addWidget(toolbar_frame)

        split = QHBoxLayout()
        split.setSpacing(s.lg)

        file_column = QVBoxLayout()
        file_column.setSpacing(s.sm)
        file_column.addWidget(label(_("FILES"), "overline"))
        self.list_scroll = QScrollArea()
        self.list_scroll.setObjectName("LogsListScroll")
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_scroll.setStyleSheet(
            "QScrollArea#LogsListScroll, QScrollArea#LogsListScroll > QWidget > QWidget "
            "{ background: transparent; }")
        list_content = QWidget()
        self.list_layout = QVBoxLayout(list_content)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(s.sm)
        self.list_layout.addStretch(1)
        self.list_scroll.setWidget(list_content)
        file_column.addWidget(self.list_scroll, 1)
        split.addLayout(file_column, 1)

        viewer_column = QVBoxLayout()
        viewer_column.setSpacing(s.sm)
        viewer_header = QFrame()
        viewer_header.setObjectName("ViewerHeader")
        viewer_header_layout = QHBoxLayout(viewer_header)
        viewer_header_layout.setContentsMargins(s.md, s.xs, s.md, s.xs)
        self.selection_label = label("", "caption")
        self.selection_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                           QSizePolicy.Policy.Preferred)
        viewer_header_layout.addWidget(self.selection_label, 1)
        viewer_column.addWidget(viewer_header)
        self.viewer = ConsoleView(logs.LOG_VIEW_LINES, read_only=True)
        viewer_column.addWidget(self.viewer, 1)
        split.addLayout(viewer_column, 2)
        root.addLayout(split, 1)

        self.files: list[logs.LogFile] = []
        self.rows: dict[Path, QWidget] = {}
        self.cards: dict[Path, Card] = {}
        self.selected: logs.LogFile | None = None
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.refresh()

    def page_title(self) -> str:
        return _("Logs")

    # --------------------------------------------------------------- listing

    def refresh(self) -> None:
        s = TOKENS.spacing
        self.files = self._list_files()
        for row in self.rows.values():
            self._group.removeButton(row)  # type: ignore[arg-type]
        _clear_layout(self.list_layout)
        self.rows.clear()
        self.cards.clear()
        self.selected = None

        self.count_label.setText(_("{count} files", count=len(self.files)))
        self.folder_button.setEnabled(bool(self.files))
        self.latest_button.setEnabled(bool(self.files))
        self.delete_button.setEnabled(bool(self.files))
        if not self.files:
            self.selection_label.setText("")
            self.viewer.set_lines([_("No logs available.")])
            self.list_layout.addWidget(EmptyState(
                "receipt-outline", _("No logs available."), self._empty_hint))
            self.list_layout.addStretch(1)
            return

        for item in self.files:
            # One outlined card per file: a continuous list of bare buttons was
            # hard to scan and looked like a single very long log file.
            card = Card(padding=s.sm)
            card.setObjectName("LogFileCard")
            card.layout_.setSpacing(0)
            row = button("", "file-document-outline", variant="nav",
                         icon_color=TOKENS.palette.text_muted,
                         tooltip=str(item.path))
            row.setObjectName("LogFileRow")
            row.setText(f"{item.source} · {item.name}\n{item.when} · "
                        f"{_format_size(item.size)}")
            row.setCheckable(True)
            row.clicked.connect(lambda _checked=False, target=item: self._select(target))
            card.layout_.addWidget(row)
            self._group.addButton(row)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)
            self.rows[item.path] = row
            self.cards[item.path] = card
        self.list_scroll.verticalScrollBar().setValue(0)
        self._select(self.files[0])

    def _show_latest(self) -> None:
        """Scroll the list back to the top and open the newest file."""
        if self.files:
            self.list_scroll.verticalScrollBar().setValue(0)
            latest = self.files[0]
            self._select(latest)
            row = self.rows.get(latest.path)
            if row is not None:
                self.list_scroll.ensureWidgetVisible(row, 0, 0)

    def _select(self, item: logs.LogFile) -> None:
        self.selected = item
        for path, row in self.rows.items():
            active = path == item.path
            row.setChecked(active)
            set_prop(row, "selected", "true" if active else "false")
        for path, card in self.cards.items():
            set_prop(card, "selected", "true" if path == item.path else "false")
        self.selection_label.setText(f"{item.source} · {item.name}  ·  {item.when}")
        try:
            lines = item.read_lines()
        except OSError as exc:
            lines = [_("Can't read this log: {error}", error=exc)]
        self.viewer.set_lines(lines)
        # Lines are newest first, so the newest entry belongs at the top. The
        # document is laid out after this call, so jump again once Qt is done.
        self.viewer.log.verticalScrollBar().setValue(0)
        QTimer.singleShot(0, self._scroll_viewer_top)

    def _scroll_viewer_top(self) -> None:
        try:
            self.viewer.log.verticalScrollBar().setValue(0)
        except RuntimeError:
            pass

    def _open_folder(self) -> None:
        folder = self.selected.path.parent if self.selected else self._folder
        open_file_explorer(folder)

    def _delete_selected(self) -> None:
        item = self.selected
        if item is None:
            return
        dialog = MessageDialog(
            self, _("Delete log file?"),
            _("Delete {file}? This cannot be undone.", file=item.name),
            confirm=_("Delete"), cancel=_("Cancel"),
            confirm_variant="danger", confirm_icon="delete")

        def deleted(_result: object) -> None:
            self.refresh()
            sweep_from(self, _("Swept away"))

        dialog.accepted.connect(lambda: run_blocking(
            item.path.unlink, missing_ok=True, success=_("Log deleted"),
            on_success=deleted))
        dialog.open()
