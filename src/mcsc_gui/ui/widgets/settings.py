"""Reusable building blocks for settings screens.

Modern settings are a list of short rows: what the option is, one line that
explains it, and the control on the right. :class:`SettingsRow` and
:class:`SettingsGroup` keep that structure in one place so every settings
screen looks the same.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.common import label


class SettingsRow(QFrame):
    """Title + explanation on the left, one control on the right."""

    def __init__(self, title: str, description: str = "", control: QWidget | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        s = TOKENS.spacing
        row = QHBoxLayout(self)
        row.setContentsMargins(s.md, s.sm + 2, s.md, s.sm + 2)
        row.setSpacing(s.lg)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title_label = label(title, "title")
        self.title_label.setObjectName("SettingsRowTitle")
        texts.addWidget(self.title_label)
        self.description_label = None
        if description:
            self.description_label = label(description, "caption", wrap=True)
            self.description_label.setObjectName("SettingsRowDescription")
            texts.addWidget(self.description_label)
        row.addLayout(texts, 1)

        self.control = control
        if control is not None:
            control.setAccessibleName(control.accessibleName() or title)
            self.title_label.setBuddy(control)
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)


class SettingsGroup(QFrame):
    """A rounded card that holds a titled list of :class:`SettingsRow`."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsGroup")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        s = TOKENS.spacing
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(s.xs, s.xs, s.xs, s.xs)
        self._layout.setSpacing(0)
        self._rows = 0
        if title:
            caption = label(title, "overline")
            caption.setObjectName("SettingsGroupTitle")
            caption.setContentsMargins(s.sm, s.xs, s.sm, 2)
            self._layout.addWidget(caption)

    def add_row(self, row: SettingsRow) -> None:
        if self._rows:
            self._add_divider()
        self._layout.addWidget(row)
        self._rows += 1

    def add_widget(self, widget: QWidget) -> None:
        """Add a free widget to the group (used for notes under a row)."""
        self._layout.addWidget(widget)

    def _add_divider(self) -> None:
        wrap = QWidget(self)
        line = QHBoxLayout(wrap)
        line.setContentsMargins(TOKENS.spacing.md, 0, TOKENS.spacing.md, 0)
        divider = QFrame(wrap)
        divider.setObjectName("SettingsDivider")
        divider.setFixedHeight(1)
        line.addWidget(divider)
        self._layout.addWidget(wrap)


def settings_header(title: str, description: str = "",
                    parent: QWidget | None = None) -> QWidget:
    """The heading shown above the groups of a settings section."""
    header = QWidget(parent)
    layout = QVBoxLayout(header)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(TOKENS.spacing.xs)
    layout.addWidget(label(title, "headline"))
    if description:
        hint = label(description, "muted", wrap=True)
        hint.setObjectName("SettingsSectionHint")
        layout.addWidget(hint)
    return header
