"""One guided configuration page for every modifiable server config file.

Values are grouped by what they do (Redstone, RCON, Render, anti-cheat...)
instead of by file or nested tree. Plugin/mod configs are never included: the
source list is pymcsc's ``CONFIG_FILES`` whitelist.

Groups start closed and their rows are built only when opened. With more than
1,800 options this keeps the first paint and every search keystroke cheap.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mcsc import MinecraftServer

from mcsc_gui.core.server_manager import config_file_exists
from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui import config_help
from mcsc_gui.ui import config_sections as cs
from mcsc_gui.ui.config_model import BOOL, choices_for
from mcsc_gui.ui.navigator import GUIDED_CONFIG
from mcsc_gui.ui.pages.server_base import ServerPage
from mcsc_gui.ui.server_events import ServerEvents
from mcsc_gui.ui.tasks import run_blocking
from mcsc_gui.ui.theme.icons import icon
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.card import Card
from mcsc_gui.ui.widgets.common import NumberControl, ToggleSwitch, button, label
from mcsc_gui.ui.widgets.motd_editor import MotdEditor
from mcsc_gui.ui.widgets.overlay_dialog import MessageDialog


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


class SectionHeader(QFrame):
    """Clickable title of a config group; shows a chevron for its state."""

    clicked = Signal()

    def __init__(self, title: str, icon_name: str, count: int,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GuidedSectionHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(_("Click to show or hide these options"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.spacing.sm)

        section_icon = QLabel()
        section_icon.setPixmap(icon(icon_name, TOKENS.palette.accent).pixmap(18, 18))
        layout.addWidget(section_icon)
        layout.addWidget(label(_(title), "title"))
        self.count_label = label(_("{count} options", count=count), "caption")
        self.count_label.setObjectName("GuidedCount")
        layout.addWidget(self.count_label)
        layout.addStretch(1)
        self.chevron = QLabel()
        self.chevron.setObjectName("GuidedChevron")
        layout.addWidget(self.chevron)
        self.set_expanded(False)

    def set_expanded(self, expanded: bool) -> None:
        """Reflect the open state in the chevron and the stylesheet."""
        self.setProperty("expanded", "true" if expanded else "false")
        self.chevron.setPixmap(icon(
            "chevron-down" if expanded else "chevron-right",
            TOKENS.palette.text_muted).pixmap(16, 16))
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)


class ServerGuidedConfigPage(ServerPage):
    """Guided, section-based editor for all editable server config files."""

    section = GUIDED_CONFIG

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        self.body.addWidget(label(
            _("All editable server settings, grouped by what they change. Plugin and mod configs "
              "are not listed here."), "muted", wrap=True))
        self.body.addWidget(label(_("Click a group to open its options."), "caption", wrap=True))
        self.body.addWidget(label(
            _("Every option explains what it does and shows its default and safe range. "
              "Switches, sliders and dropdowns make changes hard to get wrong."),
            "caption", wrap=True))

        toolbar = QHBoxLayout()
        toolbar.setSpacing(s.sm)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Find a setting"))
        self.search.setClearButtonEnabled(True)
        # Debounce: typing a long query otherwise filters thousands of rows on
        # every single keystroke and makes the page feel stuck.
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(140)
        self._filter_timer.timeout.connect(self._filter)
        self.search.textChanged.connect(self._filter_timer.start)
        toolbar.addWidget(self.search, 1)
        self.save_button = button(_("Apply changes"), "save", variant="primary")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save)
        toolbar.addWidget(self.save_button)
        self.body.addLayout(toolbar)
        self.status = label("", "caption", wrap=True)
        self.body.addWidget(self.status)

        motd_card = Card(padding=s.md)
        motd_card.setObjectName("GuidedSection")
        motd_head = QHBoxLayout()
        motd_head.setSpacing(s.sm)
        motd_head.addWidget(label(_("MOTD"), "overline"), 1)
        motd_head.addWidget(label(_("Shown in the multiplayer list"), "caption"))
        motd_card.layout_.addLayout(motd_head)
        self.motd = MotdEditor()
        self.motd.changed.connect(lambda: self._set_dirty(True))
        motd_card.layout_.addWidget(self.motd)

        # MOTD and groups share one page-wide scroll area: scrolling moves the
        # MOTD off-screen and reveals all the settings below it, instead of
        # squeezing the groups into a tiny separate box.
        self.scroll = QScrollArea()
        self.scroll.setObjectName("ConfigScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(s.md)
        content_layout.addWidget(motd_card)
        content_layout.addWidget(label(_("SERVER SETTINGS"), "overline"))
        sections = QWidget()
        self.sections_layout = QVBoxLayout(sections)
        self.sections_layout.setContentsMargins(0, 0, 0, 0)
        self.sections_layout.setSpacing(s.md)
        self.sections_layout.addStretch(1)
        content_layout.addWidget(sections)
        content_layout.addStretch(1)
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        self.options: list[cs.GuidedOption] = []
        self.raw: dict[str, Any] = {}
        self.controls: dict[tuple[str, tuple[str, ...]], QWidget] = {}
        self.section_options: dict[str, list[cs.GuidedOption]] = {}
        self.section_cards: dict[str, Card] = {}
        self.section_bodies: dict[str, QWidget] = {}
        self.section_layouts: dict[str, QVBoxLayout] = {}
        self.section_headers: dict[str, SectionHeader] = {}
        self.section_rows: dict[str, list[tuple[cs.GuidedOption, QWidget]]] = {}
        self.expanded: set[str] = set()
        self._built_rows: dict[str, set[tuple[str, tuple[str, ...]]]] = {}
        self._option_search: dict[tuple[str, tuple[str, ...]], str] = {}
        self._help_cache: dict[tuple[str, tuple[str, ...]], str] = {}
        self._dirty = False
        self._initial_motd = ""
        self._loaded = False
        self._load()

    # --------------------------------------------------------------- loading

    def _load(self) -> None:
        self.status.setText(_("Loading settings..."))
        run_blocking(cs.collect, self.server, on_success=self._show_options)
        run_blocking(self._read_motd, on_success=self._show_motd)

    def _read_motd(self) -> str:
        if not config_file_exists(self.server, "server.properties"):
            return "A Minecraft Server"
        try:
            return str(self.server.read_properties().get("motd", "A Minecraft Server"))
        except OSError:
            return "A Minecraft Server"

    def _show_motd(self, value: str) -> None:
        self._initial_motd = value
        self.motd.blockSignals(True)
        self.motd.set_value(value, server_dir=self.server.server_dir)
        self.motd.blockSignals(False)

    def _show_options(self, loaded: tuple[list[cs.GuidedOption], dict[str, Any]]) -> None:
        self.options, self.raw = loaded
        self.controls.clear()
        self.section_cards.clear()
        self.section_bodies.clear()
        self.section_layouts.clear()
        self.section_headers.clear()
        self.section_options.clear()
        self.section_rows.clear()
        self.expanded.clear()
        self._built_rows.clear()
        self._option_search.clear()
        self._help_cache.clear()
        _clear_layout(self.sections_layout)

        grouped: dict[str, list[cs.GuidedOption]] = {}
        for option in self.options:
            grouped.setdefault(option.section, []).append(option)
            # Help text (already cached) and the casefolded join are expensive
            # across ~1,800 options: compute them once, not on every keystroke.
            self._option_search[(option.filename, option.path)] = self._search_text(option)

        for section_id, title, icon_name in cs.SECTIONS:
            options = grouped.get(section_id, [])
            if not options:
                continue
            self.section_options[section_id] = options
            card = Card(padding=TOKENS.spacing.md)
            card.setObjectName("GuidedSection")
            card.layout_.setSpacing(0)
            header = SectionHeader(title, icon_name, len(options))
            header.clicked.connect(
                lambda _checked=False, sid=section_id: self._toggle_section(sid))
            card.layout_.addWidget(header)
            body = QWidget()
            body.setObjectName("GuidedSectionBody")
            body_layout = QVBoxLayout(body)
            body_layout.setContentsMargins(0, TOKENS.spacing.sm, 0, 0)
            body_layout.setSpacing(TOKENS.spacing.sm)
            if section_id == "RCON":
                body_layout.addWidget(label(
                    _("RCON lets control panels run server commands. Keep it off unless you need "
                      "it, and use a strong password."), "muted", wrap=True))
            if section_id == "REDSTONE":
                body_layout.addWidget(label(
                    _("VANILLA makes Paper/Purpur redstone behave like vanilla. The other modes "
                      "are faster but can change circuits."), "muted", wrap=True))
            body.setVisible(False)
            card.layout_.addWidget(body)
            self.sections_layout.insertWidget(self.sections_layout.count() - 1, card)
            self.section_cards[section_id] = card
            self.section_headers[section_id] = header
            self.section_bodies[section_id] = body
            self.section_layouts[section_id] = body_layout
        self._loaded = True
        self.status.setText(_("{count} settings loaded", count=len(self.options)))
        self._filter()

    # ------------------------------------------------------------- groups

    def _toggle_section(self, section_id: str) -> None:
        """Open or close a group; rows are created the first time it opens."""
        body = self.section_bodies.get(section_id)
        header = self.section_headers.get(section_id)
        if body is None or header is None:
            return
        if section_id in self.expanded:
            self.expanded.discard(section_id)
            body.setVisible(False)
            header.set_expanded(False)
            return
        self.expanded.add(section_id)
        self._build_section(section_id)
        body.setVisible(True)
        header.set_expanded(True)
        self._filter()

    def _build_section(self, section_id: str) -> None:
        """Build every row of a group (used when a user opens it by hand)."""
        self._ensure_rows(section_id, self.section_options.get(section_id, ()))

    def _ensure_rows(self, section_id: str, options) -> None:
        """Create only the row widgets that do not exist yet, once each."""
        built = self._built_rows.setdefault(section_id, set())
        body_layout = self.section_layouts[section_id]
        rows = self.section_rows.setdefault(section_id, [])
        for option in options:
            identity = (option.filename, option.path)
            if identity in built:
                continue
            row = self._option_row(option)
            body_layout.addWidget(row)
            rows.append((option, row))
            built.add(identity)

    def _help(self, option: cs.GuidedOption) -> str:
        key = (option.filename, option.path)
        text = self._help_cache.get(key)
        if text is None:
            server_type = getattr(getattr(self.server, "config", None), "server_type", None)
            text = option.help_text(server_type)
            self._help_cache[key] = text
        return text

    def _search_text(self, option: cs.GuidedOption) -> str:
        return " ".join((option.dotted, option.source, option.kind,
                         self._help(option))).casefold()

    def _option_row(self, option: cs.GuidedOption) -> QWidget:
        row = QWidget()
        row.setObjectName("GuidedOptionRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, TOKENS.spacing.xs, 0, TOKENS.spacing.xs)
        layout.setSpacing(TOKENS.spacing.lg)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        key = label(config_help.human_name(option.dotted), "title")
        key.setObjectName("GuidedKey")
        texts.addWidget(key)
        source = label(f"{option.dotted}  ·  {option.source}", "overline")
        source.setObjectName("GuidedSource")
        texts.addWidget(source)
        help_text = self._help(option)
        description = label(help_text, "muted", wrap=True)
        description.setObjectName("GuidedHelp")
        texts.addWidget(description, 1)
        meta = label(config_help.meta_line(
            option.dotted, option.value, kind=option.kind), "caption")
        meta.setObjectName("GuidedMeta")
        meta.setVisible(bool(meta.text()))
        texts.addWidget(meta)
        layout.addLayout(texts, 1)

        control = self._build_control(option, help_text)
        control.setObjectName("GuidedControl")
        control.setToolTip(help_text)
        if isinstance(control, ToggleSwitch):
            control.toggled.connect(lambda: self._set_dirty(True))
        elif isinstance(control, NumberControl):
            control.changed.connect(lambda: self._set_dirty(True))
        elif isinstance(control, QComboBox):
            control.currentTextChanged.connect(lambda: self._set_dirty(True))
        else:
            control.textChanged.connect(lambda: self._set_dirty(True))
        self.controls[(option.filename, option.path)] = control
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_control(self, option: cs.GuidedOption, help_text: str) -> QWidget:
        """The friendliest control for this value: switch, dropdown, stepper, text."""
        if option.kind == BOOL:
            control = ToggleSwitch()
            control.setChecked(bool(option.value))
            return control

        choices = self._choices(option)
        if choices:
            control = QComboBox()
            labels = config_help.choice_labels(option.key)
            for choice in choices:
                control.addItem(choice)
                control.setItemData(control.count() - 1, labels.get(choice, ""),
                                    Qt.ItemDataRole.ToolTipRole)
            current = str(option.value)
            index = control.findText(current, Qt.MatchFlag.MatchExactly)
            if index >= 0:
                control.setCurrentIndex(index)
            elif current:
                control.addItem(current)
                control.setCurrentText(current)
            return control

        if option.kind in ("int", "float"):
            spec = config_help.value_spec(option.dotted, option.value)
            return NumberControl(
                option.value, minimum=spec.minimum, maximum=spec.maximum,
                step=spec.step, decimals=spec.decimals, unit=spec.unit)

        control = QLineEdit(str(option.value))
        if option.key.lower() == "rcon.password":
            control.setEchoMode(QLineEdit.EchoMode.Password)
        return control

    @staticmethod
    def _choices(option: cs.GuidedOption) -> tuple[str, ...]:
        if option.key == "redstone-implementation":
            return cs.REDSTONE_CHOICES
        return choices_for(option.key)

    # -------------------------------------------------------------- filtering

    def _filter(self) -> None:
        """Show only groups/rows matching the query; never rebuild existing rows."""
        if not self._loaded:
            return
        query = self.search.text().strip().casefold()
        for section_id, options in self.section_options.items():
            if query:
                matches = [option for option in options
                           if query in self._option_search.get(
                               (option.filename, option.path), "")]
            else:
                matches = options
            header = self.section_headers[section_id]
            # Hide the whole card, not just its header: a card with no matches
            # would otherwise stay in the layout as an empty rectangle.
            self.section_cards[section_id].setVisible(bool(matches))
            header.setVisible(bool(matches))
            header.count_label.setText(_(
                "{count} matches", count=len(matches)) if query else _(
                "{count} options", count=len(options)))
            if not matches:
                if section_id in self.expanded:
                    self.expanded.discard(section_id)
                    self.section_bodies[section_id].setVisible(False)
                    header.set_expanded(False)
                continue
            if query:
                # Only matching rows are created while searching: a broad query
                # no longer builds every option in the page at once.
                self._ensure_rows(section_id, matches)
                if section_id not in self.expanded:
                    self.expanded.add(section_id)
                    self.section_bodies[section_id].setVisible(True)
                    header.set_expanded(True)
                visible = {(option.filename, option.path) for option in matches}
            else:
                # A group opened by a search is completed only when the user
                # clears the query, not on every keystroke.
                if section_id in self.expanded:
                    self._ensure_rows(section_id, options)
                visible = None
            for option, row in self.section_rows.get(section_id, ()):
                want = True if visible is None else (
                    (option.filename, option.path) in visible)
                if row.isVisible() != want:
                    row.setVisible(want)

    # ----------------------------------------------------------------- saving

    def _control_value(self, control: QWidget, option: cs.GuidedOption) -> Any:
        if not cs.is_editable_scalar(option.value):
            # Defensive: a complex value must never be flattened into text.
            return option.value
        if isinstance(control, ToggleSwitch):
            return control.isChecked()
        if isinstance(control, NumberControl):
            if option.kind == "int":
                return int(control.value())
            if option.kind == "float":
                return float(control.value())
            return control.value()
        if isinstance(control, QComboBox):
            data = control.currentData()
            return data if data is not None else control.currentText()
        text = control.text()
        if option.kind == "int":
            try:
                return int(text)
            except ValueError:
                return option.value
        if option.kind == "float":
            try:
                return float(text)
            except ValueError:
                return option.value
        if option.kind == "bool":  # plain text fallback should never happen
            return text.strip().lower() == "true"
        return text

    def _changes(self) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        for option in self.options:
            control = self.controls.get((option.filename, option.path))
            if control is None:
                continue
            value = self._control_value(control, option)
            if value == option.value:
                continue
            data = changes.setdefault(option.filename, deepcopy(self.raw.get(option.filename, {})))
            if option.filename.endswith(".properties"):
                value = cs.to_property_text(value)
            cs.set_path(data, option.path, value)
        motd = self.motd.value()
        if motd != self._initial_motd:
            data = changes.setdefault("server.properties",
                                      deepcopy(self.raw.get("server.properties", {})))
            data["motd"] = motd
        return changes

    def _write_changes(self, changes: dict[str, Any]) -> None:
        for filename, data in changes.items():
            # A server that has not generated a nested config yet still needs
            # the option the user just changed (e.g. Paper redstone).
            self.server.config_file_path(filename).parent.mkdir(
                parents=True, exist_ok=True)
            self.server.write_config(filename, data)
        self.motd.save_icon(self.server.server_dir)

    def save(self, on_saved: Callable[[], None] | None = None) -> None:
        if not self._loaded or not self._dirty:
            return
        changes = self._changes()
        if not changes:
            self._set_dirty(False)
            return

        def done(_result) -> None:
            self._dirty = False
            self.save_button.setEnabled(False)
            self.status.setText(_("Settings saved. Some options need a restart."))
            self.title_changed.emit(self.page_title())
            self._events.config_changed.emit(self.server.id)
            if callable(on_saved):
                on_saved()

        run_blocking(self._write_changes, changes, success=_("Settings saved"),
                     disable=[self.save_button], on_success=done)

    def _set_dirty(self, dirty: bool = True) -> None:
        if self._dirty == dirty:
            return
        self._dirty = dirty
        self.save_button.setEnabled(self._loaded and dirty)
        self.title_changed.emit(self.page_title() + (" •" if dirty else ""))

    # ------------------------------------------------------------- navigation

    def refresh(self) -> None:
        super().refresh()
        if not self._dirty:
            self._load()

    def can_leave(self) -> bool:
        return not self._dirty

    def confirm_leave(self, proceed: Callable[[], None]) -> None:
        dialog = MessageDialog(
            self, _("Discard changes?"),
            _("You have unsaved configuration changes. Do you want to discard them?"),
            confirm=_("Discard"), cancel=_("Keep editing"), confirm_variant="danger",
            confirm_icon="delete",
        )

        def discard() -> None:
            self._dirty = False
            proceed()

        dialog.accepted.connect(discard)
        dialog.open()
