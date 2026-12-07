"""Editor of a server config file (US5)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QStackedLayout,
    QTableView,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from mcsc import MinecraftServer

from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui import config_help, config_model as cm
from mcsc_gui.ui.tasks import run_blocking
from mcsc_gui.ui.theme.icons import icon
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import (
    NumberControl,
    ToggleSwitch,
    button,
    label,
    set_prop,
)
from mcsc_gui.ui.widgets.overlay_dialog import MessageDialog
from mcsc_gui.ui.widgets.spinner import Spinner


class ConfigEditorPage(QWidget):
    title_changed = Signal(str)
    saved = Signal()

    def __init__(self, server: MinecraftServer, filename: str,
                 parent: QWidget | None = None, *, heading: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self.server = server
        self.filename = filename
        self.heading = heading
        self.properties = PurePosixPath(filename).suffix.lower() == ".properties"
        self._dirty = False
        self._loaded = False
        self._updating = False
        self._load_error: str | None = None
        self.model = QStandardItemModel(self)
        s = TOKENS.spacing

        root = QVBoxLayout(self)
        root.setContentsMargins(TOKENS.page_padding_x, TOKENS.page_padding_y,
                                TOKENS.page_padding_x, TOKENS.page_padding_y)
        root.setSpacing(s.md)

        header = QHBoxLayout()
        header.setSpacing(s.md)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label(self.heading or _("CONFIG FILE"), "overline"))
        titles.addWidget(label(filename, "headline"))
        self.status_label = label(server.name, "muted")
        titles.addWidget(self.status_label)
        header.addLayout(titles, 1)
        root.addLayout(header)

        # Search and file actions live on their own row: sharing the title row
        # squeezed the table on narrower windows.
        toolbar = QHBoxLayout()
        toolbar.setSpacing(s.sm)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search settings…"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", TOKENS.palette.text_muted),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.setMinimumWidth(220)
        self.search.setAccessibleName(_("Search"))
        toolbar.addWidget(self.search, 1)
        self.add_button = button(_("Add entry"), "add")
        self.add_button.clicked.connect(self.add_entry)
        toolbar.addWidget(self.add_button)
        self.save_button = button(_("Save"), "save", variant="primary",
                                  tooltip=_("Save") + " (Ctrl+S)")
        self.save_button.clicked.connect(self.save)
        toolbar.addWidget(self.save_button)
        root.addLayout(toolbar)

        # Player tracking rewrites these keys at every start: say so
        self.managed_hint = label(
            _("Breeze manages enable-query and query.port to show the online players: they are "
              "turned back on at every start. Turn off \"Track online players\" in the server "
              "settings to change them."), "muted", wrap=True)
        self.managed_hint.setVisible(sm.manages_query_keys(server, filename))
        root.addWidget(self.managed_hint)

        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setRecursiveFilteringEnabled(True)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        # Filtering recreates an index widget for every surviving value cell,
        # so debounce: one pass after the user stops typing, not per keystroke.
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(140)
        self._filter_timer.timeout.connect(self._apply_search)
        self.search.textChanged.connect(self._filter_timer.start)

        self._content = QStackedLayout()
        loading = QWidget()
        loading_layout = QHBoxLayout(loading)
        loading_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.addWidget(Spinner(28))
        self._content.addWidget(loading)
        self.view: QTableView | QTreeView | None = None
        # A large card around the table: the settings pane now owns the whole
        # remaining height, so more rows are visible and scrolling is smooth.
        pane = Card(padding=0)
        pane.layout_.setContentsMargins(s.xs, s.xs, s.xs, s.xs)
        pane.layout_.setSpacing(0)
        pane.layout_.addLayout(self._content, 1)
        root.addWidget(pane, 1)

        # The explanation follows the selection below the table: keeping it out
        # of the top area leaves more rows visible, and it never reflows them.
        help_frame = QFrame()
        help_frame.setObjectName("EditorFooter")
        help_layout = QHBoxLayout(help_frame)
        help_layout.setContentsMargins(s.md, s.sm, s.md, s.sm)
        self.help_label = label(
            _("Select a setting to see what it does. Switches, sliders and dropdowns "
              "edit values safely."),
            "caption", wrap=True)
        help_layout.addWidget(self.help_label, 1)
        root.addWidget(help_frame)

        QShortcut(QKeySequence.StandardKey.Save, self, activated=self.save)
        self._update_actions()
        run_blocking(server.read_config, filename, on_success=self._loaded_data,
                     on_error=self._load_failed)

    # ---------------------------------------------------------------- loading

    @property
    def dirty(self) -> bool:
        return self._dirty

    def page_title(self) -> str:
        return f"{self.server.name} · {self.filename}"

    def _loaded_data(self, data: Any) -> None:
        self._set_data(data if isinstance(data, dict) else {})

    def _load_failed(self, error: Exception) -> None:
        # The error toast is shown by run_task; the editor stays usable (empty)
        self._load_error = str(error)
        self._set_data({})
        self.status_label.setText(_("Can't read {file}", file=self.filename))
        set_prop(self.status_label, "role", "error")

    def _set_data(self, data: dict[str, Any]) -> None:
        def help_for(path: str) -> str:
            text = config_help.description(
                self.filename, path, self.server.config.server_type)
            meta = config_help.meta_line(path)
            return f"{text}  ·  {meta}" if meta else text

        self.model = cm.build_model(data, properties=self.properties, help_for=help_for)
        self.model.itemChanged.connect(self._on_item_changed)
        self.proxy.setSourceModel(self.model)
        flat = cm.is_flat(data)
        view: QTableView | QTreeView
        if flat:
            view = QTableView()
            view.verticalHeader().hide()
            view.setShowGrid(False)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setSortingEnabled(False)
        else:
            view = QTreeView()
            view.setUniformRowHeights(False)  # wrapped descriptions need their own height
        view.setModel(self.proxy)
        view.setAlternatingRowColors(True)
        view.setWordWrap(True)
        # Pixel scrolling is much smoother than the default per-row jump.
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        if isinstance(view, QTableView):
            view.verticalHeader().setDefaultSectionSize(38)
        view.setItemDelegate(cm.TypedDelegate(view))
        view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                             | QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.AnyKeyPressed)
        header = view.horizontalHeader() if isinstance(view, QTableView) else view.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(True)
        header.resizeSection(0, 260)
        header.resizeSection(1, 190)
        view.setAccessibleName(self.filename)
        view.selectionModel().currentChanged.connect(self._on_selection_changed)
        if self.view is not None:
            self._content.removeWidget(self.view)
            self.view.deleteLater()
        self.view = view
        self._content.addWidget(view)
        self._content.setCurrentWidget(view)
        self._install_value_widgets()
        if isinstance(view, QTableView):
            view.resizeRowsToContents()
        self._loaded = True
        self._set_dirty(False)

    # ------------------------------------------------------------------ edits

    def _on_selection_changed(self, current: QModelIndex,
                              _previous: QModelIndex | None = None) -> None:
        """Explain the selected key, just like a guided hosting control panel."""
        index = self.proxy.mapToSource(current)
        if not index.isValid():
            self.help_label.setText(_(
                "Select a setting to see what it does. Switches, sliders and dropdowns "
                "edit values safely."))
            return
        key_item = self.model.itemFromIndex(index.siblingAtColumn(0))
        parts: list[str] = []
        while key_item is not None:
            key = key_item.data(cm.KEY_ROLE)
            parts.insert(0, f"[{key}]" if isinstance(key, int) else str(key))
            key_item = key_item.parent()
        path = ".".join(p for p in parts if not p.startswith("["))
        self.help_label.setText(config_help.description(
            self.filename, path, self.server.config.server_type))

    def _value_indexes(self, parent: QModelIndex | None = None):
        """Yield value-column indexes, including children of nested config groups."""
        root = parent if parent is not None else QModelIndex()
        for row in range(self.proxy.rowCount(root)):
            index = self.proxy.index(row, 1, root)
            yield index
            yield from self._value_indexes(self.proxy.index(row, 0, root))

    def _install_value_widgets(self) -> None:
        """Put one real control in every boolean/enum/number cell, nested ones included.

        Idempotent on purpose: proxy filtering deletes ``setIndexWidget``
        controls, so the same cell can need a fresh control after a search.
        """
        if self.view is None:
            return
        for proxy_index in self._value_indexes():
            source_index = self.proxy.mapToSource(proxy_index)
            value_item = self.model.itemFromIndex(source_index)
            if value_item is None:
                continue
            key_item = self.model.itemFromIndex(source_index.siblingAtColumn(0))
            key = key_item.data(cm.KEY_ROLE) if key_item is not None else ""
            kind = value_item.data(cm.TYPE_ROLE)
            is_bool = kind == cm.BOOL
            choices = () if is_bool else cm.choices_for(key)
            is_number = kind in (cm.INT, cm.FLOAT)
            existing = self.view.indexWidget(proxy_index)
            if is_bool and isinstance(existing, ToggleSwitch):
                continue
            if choices and isinstance(existing, QComboBox):
                continue
            if is_number and isinstance(existing, NumberControl):
                continue
            if existing is not None:
                self.view.setIndexWidget(proxy_index, None)
            if is_bool:
                control = ToggleSwitch()
                control.setAccessibleName(str(key))
                control.setToolTip(value_item.toolTip())
                control.setChecked(value_item.checkState() == Qt.CheckState.Checked)
                control.toggled.connect(
                    lambda checked, target=value_item: self._on_switch_changed(target, checked))
                self.view.setIndexWidget(proxy_index, control)
                continue
            if choices:
                control_combo = QComboBox()
                control_combo.setAccessibleName(str(key))
                control_combo.setToolTip(value_item.toolTip())
                control_combo.setMaximumHeight(30)
                labels = config_help.choice_labels(str(key))
                for choice in choices:
                    control_combo.addItem(choice.capitalize(), choice)
                    control_combo.setItemData(
                        control_combo.count() - 1, labels.get(choice, ""),
                        Qt.ItemDataRole.ToolTipRole)
                if value_item.text() and control_combo.findData(value_item.text()) < 0:
                    control_combo.addItem(value_item.text(), value_item.text())
                index = control_combo.findData(value_item.text())
                control_combo.setCurrentIndex(max(0, index))
                control_combo.currentIndexChanged.connect(
                    lambda current, target=value_item, combo=control_combo:
                    self._on_combo_changed(target, combo, current))
                self.view.setIndexWidget(proxy_index, control_combo)
                continue
            if is_number:
                self._install_number_widget(proxy_index, value_item, key_item, kind)

    def _install_number_widget(self, proxy_index: QModelIndex, value_item: QStandardItem,
                               key_item: QStandardItem | None, kind: str) -> None:
        """A stepper/slider for integer and decimal values, bounded by a safe range."""
        path = self._dotted_path(key_item)
        try:
            current = cm._parse(kind, value_item.text(), value_item.data(cm.ORIGINAL_ROLE))
        except Exception:  # pylint: disable=broad-exception-caught
            current = value_item.text()
        spec = config_help.value_spec(path, current)
        control = NumberControl(
            current, minimum=spec.minimum, maximum=spec.maximum,
            step=spec.step, decimals=1 if kind == cm.FLOAT else spec.decimals,
            unit=spec.unit, slider=False)
        control.setToolTip(value_item.toolTip())
        control.setAccessibleName(path or str(value_item.text()))
        control.changed.connect(
            lambda target=value_item, c=control: self._on_number_changed(target, c))
        self.view.setIndexWidget(proxy_index, control)

    def _dotted_path(self, key_item: QStandardItem | None) -> str:
        parts: list[str] = []
        while key_item is not None:
            key = key_item.data(cm.KEY_ROLE)
            parts.insert(0, f"[{key}]" if isinstance(key, int) else str(key))
            key_item = key_item.parent()
        return ".".join(part for part in parts if not part.startswith("["))

    def _apply_search(self) -> None:
        """Run the debounced filter, then repair the widgets Qt just replaced."""
        self.proxy.setFilterFixedString(self.search.text())
        self._refresh_value_widgets()

    def _refresh_value_widgets(self) -> None:
        """Rebuild widgets for rows that filtering brought back, then sync them."""
        self._install_value_widgets()
        self._sync_value_widgets()

    def _sync_value_widgets(self) -> None:
        """Reflect model edits (also made directly in tests) in the embedded controls."""
        if self.view is None:
            return
        for proxy_index in self._value_indexes():
            control = self.view.indexWidget(proxy_index)
            if control is None:
                continue
            source_index = self.proxy.mapToSource(proxy_index)
            value_item = self.model.itemFromIndex(source_index)
            if value_item is None:
                continue
            control.blockSignals(True)
            try:
                if isinstance(control, ToggleSwitch):
                    control.setChecked(value_item.checkState() == Qt.CheckState.Checked)
                elif isinstance(control, NumberControl):
                    control.setText(value_item.text())
                elif isinstance(control, QComboBox):
                    index = control.findData(value_item.text())
                    if index < 0:
                        control.addItem(value_item.text(), value_item.text())
                        index = control.findData(value_item.text())
                    control.setCurrentIndex(max(0, index))
            finally:
                control.blockSignals(False)

    def _on_number_changed(self, item: QStandardItem, control: NumberControl) -> None:
        item.setText(control.text())

    def _on_switch_changed(self, item: QStandardItem, checked: bool) -> None:
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _on_combo_changed(self, item: QStandardItem, combo: QComboBox, index: int) -> None:
        value = combo.itemData(index)
        item.setText(str(value if value is not None else combo.itemText(index)))

    def _on_item_changed(self, item: QStandardItem) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            if item.data(cm.TYPE_ROLE) == cm.BOOL:
                item.setText("")  # the switch is the only boolean control shown
            cm.mark_dirty(item)
        finally:
            self._updating = False
        # Let dataChanged reach the proxy, then repair any widget that a filter
        # removed and refresh all surviving controls from the model.
        self._refresh_value_widgets()
        if self.view is not None:
            self.view.viewport().update()
        self._set_dirty(True)

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty
        self._update_actions()
        title = self.page_title() + (" •" if dirty else "")
        self.title_changed.emit(title)

    def _update_actions(self) -> None:
        self.save_button.setEnabled(self._loaded and self._dirty)
        self.add_button.setVisible(self.properties)
        self.add_button.setEnabled(self._loaded)

    def add_entry(self) -> None:
        index = cm.add_entry(self.model, _("new-key"))
        self._set_dirty(True)
        if self.view is not None:
            proxy_index = self.proxy.mapFromSource(index)
            self.view.scrollTo(proxy_index)
            self.view.setCurrentIndex(proxy_index)
            self.view.edit(proxy_index)

    def data(self) -> dict[str, Any]:
        return cm.model_to_data(self.model)

    def save(self, on_saved: Callable[[], None] | None = None) -> None:
        if not self._loaded or not self._dirty:
            return
        data = self.data()

        def done(_result) -> None:
            self._clear_marks()
            self._set_dirty(False)
            self.saved.emit()
            if callable(on_saved):
                on_saved()

        run_blocking(self.server.write_config, self.filename, data, success=_("Saved"),
                     disable=[self.save_button], on_success=done)

    def _clear_marks(self) -> None:
        def walk(parent: QStandardItem) -> None:
            for row in range(parent.rowCount()):
                for column in range(parent.columnCount()):
                    child = parent.child(row, column)
                    if child is not None:
                        cm.mark_dirty(child, False)
                walk(parent.child(row, 0))

        self.model.blockSignals(True)
        walk(self.model.invisibleRootItem())
        self.model.blockSignals(False)
        if self.view is not None:
            self.view.viewport().update()

    # ------------------------------------------------------------- navigation

    def can_leave(self) -> bool:
        return not self._dirty

    def confirm_leave(self, proceed: Callable[[], None]) -> None:
        dialog = MessageDialog(
            self, _("Discard changes?"),
            _("You have unsaved changes in {file}. Do you want to discard them?",
              file=self.filename),
            confirm=_("Discard"), cancel=_("Keep editing"), confirm_variant="danger",
            confirm_icon="delete",
        )

        def discard() -> None:
            self._dirty = False
            proceed()

        dialog.accepted.connect(discard)
        dialog.open()

    def dispose(self) -> None:
        pass
