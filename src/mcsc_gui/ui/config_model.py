"""
Key/value model for the config editor.

Converts the data read by ``MinecraftServer.read_config`` (a flat ``dict[str, str]``
for ``.properties``, nested dicts/lists for YAML) to a model and back. Each value
item remembers its type, so the editor can use one real switch for booleans, one
dropdown for known enumerations and a validated input for numbers. A third
column keeps each key's plain-language description visible next to its value.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QModelIndex, QRegularExpression, Qt
from PySide6.QtGui import (
    QFont,
    QRegularExpressionValidator,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import QLineEdit, QStyledItemDelegate, QStyleOptionViewItem, QWidget

from mcsc_gui.core.translations import translate as _

TYPE_ROLE = Qt.ItemDataRole.UserRole + 1
KEY_ROLE = Qt.ItemDataRole.UserRole + 2
ORIGINAL_ROLE = Qt.ItemDataRole.UserRole + 3

DICT, LIST, BOOL, INT, FLOAT, STR, NULL = "dict", "list", "bool", "int", "float", "str", "null"

# Keys with a fixed set of documented values get one real dropdown in the
# editor. Unknown keys stay free text so fork-specific values are never lost.
ENUM_CHOICES: dict[str, tuple[str, ...]] = {
    "difficulty": ("peaceful", "easy", "normal", "hard"),
    "gamemode": ("survival", "creative", "adventure", "spectator"),
    "level-type": ("default", "flat", "largebiomes", "amplified", "buffet",
                   "customized", "debug", "flatlands"),
}

_INT = re.compile(r"^-?\d+$")
_FLOAT = re.compile(r"^-?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?$")


def infer_property(value: str) -> Any:
    """Typed value of a ``.properties`` string (only when it round-trips exactly)."""
    if value in ("true", "false"):
        return value == "true"
    if _INT.match(value) and str(int(value)) == value:
        return int(value)
    return value


def type_of(value: Any) -> str:
    if isinstance(value, dict):
        return DICT
    if isinstance(value, list):
        return LIST
    if isinstance(value, bool):
        return BOOL
    if isinstance(value, int):
        return INT
    if isinstance(value, float):
        return FLOAT
    if value is None:
        return NULL
    return STR


def is_flat(data: Any) -> bool:
    return isinstance(data, dict) and not any(isinstance(v, (dict, list)) for v in data.values())


def choices_for(key: Any) -> tuple[str, ...]:
    """Documented dropdown values for ``key``, if it is a known enumeration."""
    name = str(key).rsplit(".", 1)[-1].lower()
    return ENUM_CHOICES.get(name, ())


def _value_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, dict):
        return _("{count} keys", count=len(value))
    if isinstance(value, list):
        return _("{count} items", count=len(value))
    return str(value)


def _make_value_item(value: Any, help_text: str = "") -> QStandardItem:
    kind = type_of(value)
    item = QStandardItem()
    if help_text:
        item.setToolTip(help_text)
    item.setData(kind, TYPE_ROLE)
    item.setData(value if kind not in (DICT, LIST) else None, ORIGINAL_ROLE)
    if kind == BOOL:
        item.setCheckable(True)
        item.setEditable(False)
        item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
        # The cell shows one switch widget; leaving the text empty avoids a
        # second "true"/"false" control on top of it.
        item.setText("")
    elif kind in (DICT, LIST):
        item.setEditable(False)
        item.setText(_value_text(value))
        item.setForeground(Qt.GlobalColor.gray)
    else:
        item.setText(_value_text(value))
    return item


def _append(parent: QStandardItem, key: Any, value: Any, path: tuple[str, ...],
            help_for: Callable[[str], str] | None = None) -> None:
    part = f"[{key}]" if isinstance(key, int) else str(key)
    child_path = path + (part,)
    dotted = ".".join(p for p in child_path if not p.startswith("["))
    key_item = QStandardItem(part)
    key_item.setEditable(False)
    key_item.setData(key, KEY_ROLE)
    help_text = help_for(dotted) if help_for is not None else ""
    if help_text:
        key_item.setToolTip(help_text)
    value_item = _make_value_item(value, help_text)
    description_item = QStandardItem(help_text)
    description_item.setEditable(False)
    description_item.setForeground(Qt.GlobalColor.gray)
    if isinstance(value, dict):
        for k, v in value.items():
            _append(key_item, k, v, child_path, help_for)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _append(key_item, i, v, child_path, help_for)
    parent.appendRow([key_item, value_item, description_item])


def build_model(data: Any, *, properties: bool = False,
                help_for: Callable[[str], str] | None = None) -> QStandardItemModel:
    """Model for ``data``; with ``properties=True`` string values get their inferred type."""
    model = QStandardItemModel()
    model.setHorizontalHeaderLabels([_("Key"), _("Value"), _("Description")])
    if isinstance(data, dict):
        root = model.invisibleRootItem()
        for key, value in data.items():
            if properties and isinstance(value, str):
                value = infer_property(value)
            _append(root, key, value, (), help_for)
    return model


def add_entry(model: QStandardItemModel, key: str, value: str = "") -> QModelIndex:
    """Append a new top-level string entry with an editable key."""
    key_item = QStandardItem(key)
    key_item.setData(key, KEY_ROLE)
    key_item.setEditable(True)
    value_item = _make_value_item(value)
    description_item = QStandardItem("")
    description_item.setEditable(False)
    description_item.setForeground(Qt.GlobalColor.gray)
    model.invisibleRootItem().appendRow([key_item, value_item, description_item])
    return key_item.index()


def _parse(kind: str, text: str, original: Any) -> Any:
    text = text.strip() if kind in (INT, FLOAT) else text
    if kind == INT:
        try:
            return int(text)
        except ValueError:
            return original
    if kind == FLOAT:
        try:
            return float(text)
        except ValueError:
            return original
    if kind == NULL:
        return None if text in ("", "null", "~") else text
    return text


def _item_value(key_item: QStandardItem, value_item: QStandardItem) -> Any:
    kind = value_item.data(TYPE_ROLE)
    if kind == DICT:
        return {_key(key_item.child(r, 0)): _item_value(key_item.child(r, 0), key_item.child(r, 1))
                for r in range(key_item.rowCount())}
    if kind == LIST:
        return [_item_value(key_item.child(r, 0), key_item.child(r, 1))
                for r in range(key_item.rowCount())]
    if kind == BOOL:
        return value_item.checkState() == Qt.CheckState.Checked
    return _parse(kind, value_item.text(), value_item.data(ORIGINAL_ROLE))


def _key(key_item: QStandardItem) -> Any:
    if key_item.isEditable():  # new entry: the key is what the user typed
        return key_item.text().strip()
    return key_item.data(KEY_ROLE)


def model_to_data(model: QStandardItemModel) -> dict[str, Any]:
    root = model.invisibleRootItem()
    data: dict[str, Any] = {}
    for row in range(root.rowCount()):
        key_item, value_item = root.child(row, 0), root.child(row, 1)
        key = _key(key_item)
        if key == "":
            continue
        data[key] = _item_value(key_item, value_item)
    return data


def mark_dirty(item: QStandardItem, dirty: bool = True) -> None:
    font = QFont(item.font())
    font.setBold(dirty)
    item.setFont(font)


class TypedDelegate(QStyledItemDelegate):
    """Validated number/text editors; switches and dropdowns use real widgets."""

    def createEditor(self, parent: QWidget, option: QStyleOptionViewItem,  # noqa: N802
                     index: QModelIndex) -> QWidget:
        editor = super().createEditor(parent, option, index)
        kind = index.data(TYPE_ROLE)
        if isinstance(editor, QLineEdit) and kind in (INT, FLOAT):
            pattern = _INT.pattern if kind == INT else _FLOAT.pattern
            editor.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), editor))
        return editor
