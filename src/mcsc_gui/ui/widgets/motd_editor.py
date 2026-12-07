"""MOTD editor with a live, Minecraft-coloured server-list preview."""

from __future__ import annotations

import html
import shutil
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from mcsc_gui.core.translations import translate as _
from mcsc_gui.ui.theme.tokens import TOKENS
from mcsc_gui.ui.widgets.common import button, label, set_prop

MOTD_COLORS: dict[str, str] = {
    "0": "#000000", "1": "#0000aa", "2": "#00aa00", "3": "#00aaaa",
    "4": "#aa0000", "5": "#aa00aa", "6": "#ffaa00", "7": "#aaaaaa",
    "8": "#555555", "9": "#5555ff", "a": "#55ff55", "b": "#55ffff",
    "c": "#ff5555", "d": "#ff55ff", "e": "#ffff55", "f": "#ffffff",
}

COLOR_NAMES: tuple[tuple[str, str], ...] = (
    ("Black", "0"), ("Dark blue", "1"), ("Green", "2"), ("Cyan", "3"),
    ("Red", "4"), ("Purple", "5"), ("Orange", "6"), ("Grey", "7"),
    ("Dark grey", "8"), ("Blue", "9"), ("Light green", "a"), ("Aqua", "b"),
    ("Light red", "c"), ("Magenta", "d"), ("Yellow", "e"), ("White", "f"),
)

_FORMAT_CODES = {"l": "font-weight:700;", "o": "font-style:italic;",
                 "n": "text-decoration:underline;", "m": "text-decoration:line-through;"}


_COLOR_CODES = set("0123456789abcdefklmnor")


def _to_editor_codes(value: str) -> str:
    """Minecraft ``§``/``\\u00A7`` codes to editor ``&`` codes for editing."""
    text = str(value or "").replace("\\u00A7", "§").replace("\\u00a7", "§")
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "§" and index + 1 < len(text) and text[index + 1].lower() in _COLOR_CODES:
            out.append("&")
            out.append(text[index + 1].lower())
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def to_server_motd(value: str) -> str:
    """Editor ``&`` codes to Minecraft ``§`` codes for server.properties."""
    text = str(value or "")
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "&" and index + 1 < len(text):
            code = text[index + 1].lower()
            if code == "&":
                out.append("&")
                index += 2
                continue
            if code in _COLOR_CODES:
                out.append("§")
                out.append(code)
                index += 2
                continue
        out.append(char)
        index += 1
    return "".join(out)


def parse_motd(value: str) -> tuple[str, str]:
    """Split the stored MOTD into its title and description lines."""
    text = _to_editor_codes(value).replace("\\n", "\n")
    title, sep, description = text.partition("\n")
    return title, description if sep else ""


def join_motd(title: str, description: str) -> str:
    """Encode two lines in the form Minecraft stores in server.properties."""
    title = to_server_motd(str(title or "").replace("\n", " "))
    description = to_server_motd(str(description or "").replace("\n", " "))
    return f"{title}\\n{description}" if description else title


def render_motd(text: str) -> str:
    """Minecraft ``&`` codes to a safe HTML fragment for the preview."""
    styles: list[str] = []
    color = MOTD_COLORS["f"]
    parts: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if not run:
            return
        style = f"color:{color};" + "".join(styles)
        parts.append(f'<span style="{style}">{html.escape("".join(run))}</span>')
        run.clear()

    index = 0
    raw = str(text or "")
    while index < len(raw):
        char = raw[index]
        if char == "&" and index + 1 < len(raw):
            code = raw[index + 1].lower()
            if code == "&":
                run.append("&")
                index += 2
                continue
            if code in MOTD_COLORS or code == "r" or code in _FORMAT_CODES:
                flush()
                if code in MOTD_COLORS:
                    color = MOTD_COLORS[code]
                elif code == "r":
                    color = MOTD_COLORS["f"]
                    styles.clear()
                else:
                    styles.append(_FORMAT_CODES[code])
                index += 2
                continue
        run.append(char)
        index += 1
    flush()
    return "".join(parts)


class MotdEditor(QWidget):
    """Title, description, colour codes, icon picker and a live preview."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MotdEditor")
        s = TOKENS.spacing
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(s.lg)

        form = QVBoxLayout()
        form.setSpacing(s.xs)
        form.addWidget(label(_("Title"), "overline"))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(_("Breeze Server"))
        self.title_edit.textChanged.connect(self._on_text_changed)
        form.addWidget(self.title_edit)
        form.addWidget(label(_("Description"), "overline"))
        self.description_edit = QLineEdit()
        self.description_edit.setPlaceholderText(_("A Minecraft Server"))
        self.description_edit.textChanged.connect(self._on_text_changed)
        form.addWidget(self.description_edit)

        colors = QHBoxLayout()
        colors.setSpacing(s.xs)
        self.color_combo = QComboBox()
        for name, code in COLOR_NAMES:
            self.color_combo.addItem(_(name), code)
        self.color_combo.setFixedWidth(150)
        colors.addWidget(self.color_combo)
        self.color_button = button(_("Add colour"), "palette")
        self.color_button.clicked.connect(self._insert_color)
        colors.addWidget(self.color_button)
        for text, code in (("Bold", "l"), ("Italic", "o"), ("Reset", "r")):
            fmt = QPushButton("&" + code + " " + _(text))
            fmt.setObjectName("MotdFormat")
            fmt.clicked.connect(lambda _checked=False, c=code: self._insert(f"&{c}"))
            colors.addWidget(fmt)
        colors.addStretch(1)
        form.addLayout(colors)
        root.addLayout(form, 1)

        preview = QVBoxLayout()
        preview.setSpacing(s.xs)
        preview.addWidget(label(_("Preview"), "overline"))
        self.preview_card = QLabel()
        self.preview_card.setObjectName("MotdPreview")
        self.preview_card.setTextFormat(Qt.TextFormat.RichText)
        self.preview_card.setWordWrap(True)
        self.preview_card.setMinimumSize(440, 92)
        preview.addWidget(self.preview_card)
        icon_row = QHBoxLayout()
        icon_row.setSpacing(s.sm)
        self.icon_label = QLabel()
        self.icon_label.setObjectName("MotdIcon")
        self.icon_label.setFixedSize(64, 64)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setText("64×64")
        icon_row.addWidget(self.icon_label)
        self.icon_button = button(_("Change icon"), "image")
        self.icon_button.clicked.connect(self.choose_icon)
        icon_row.addWidget(self.icon_button, 0, Qt.AlignmentFlag.AlignVCenter)
        icon_row.addStretch(1)
        preview.addLayout(icon_row)
        root.addLayout(preview, 1)

        self._icon_path: Path | None = None
        self._server_dir: Path | None = None
        self._update_preview()

    # ------------------------------------------------------------- values

    def set_value(self, value: str, *, server_dir: Path | None = None,
                  icon_path: Path | None = None) -> None:
        """Load a stored ``server.properties`` MOTD and its ``server-icon.png``."""
        title, description = parse_motd(value)
        self.title_edit.setText(title)
        self.description_edit.setText(description)
        self._server_dir = Path(server_dir) if server_dir is not None else None
        self._icon_path = None
        existing = self._server_dir / "server-icon.png" if self._server_dir else None
        self._show_icon(icon_path or (existing if existing and existing.is_file() else None))
        self._update_preview()

    def value(self) -> str:
        return join_motd(self.title_edit.text(), self.description_edit.text())

    def set_icon_path(self, path: Path | None) -> None:
        self._icon_path = Path(path) if path is not None else None
        self._show_icon(self._icon_path)

    def save_icon(self, server_dir: Path | None = None) -> None:
        """Copy the chosen PNG to ``server-icon.png``, resized to 64x64."""
        folder = Path(server_dir or self._server_dir or "")
        if self._icon_path is None or not folder.exists():
            return
        image = QImage(str(self._icon_path))
        if image.isNull():
            shutil.copyfile(self._icon_path, folder / "server-icon.png")
            return
        if image.width() != 64 or image.height() != 64:
            image = image.scaled(64, 64, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        image.save(str(folder / "server-icon.png"), "PNG")

    # ------------------------------------------------------------ internals

    def _on_text_changed(self) -> None:
        self._update_preview()
        self.changed.emit()

    def _update_preview(self) -> None:
        title = self.title_edit.text() or _("Breeze Server")
        description = self.description_edit.text() or _("A Minecraft Server")
        self.preview_card.setText(
            f'<div style="font-family:Segoe UI,Arial;font-size:15px;">'
            f"{render_motd(title)}<br/>{render_motd(description)}</div>")

    def _show_icon(self, path: Path | None) -> None:
        if path is None:
            self.icon_label.setPixmap(QPixmap())
            self.icon_label.setText("64×64")
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.icon_label.setPixmap(QPixmap())
            self.icon_label.setText("64×64")
            return
        self.icon_label.setPixmap(pixmap.scaled(
            64, 64, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        self.icon_label.setText("")

    def _active_edit(self) -> QLineEdit:
        return (self.description_edit if self.description_edit.hasFocus()
                else self.title_edit)

    def _insert(self, code: str) -> None:
        edit = self._active_edit()
        edit.insert(code)
        edit.setFocus()

    def _insert_color(self) -> None:
        code = str(self.color_combo.currentData() or "f")
        self._insert(f"&{code}")

    def choose_icon(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Choose a server icon"), "", _("PNG images") + " (*.png)")
        if not path:
            return
        self.set_icon_path(Path(path))
        set_prop(self.icon_button, "highlight", "true")
        self.changed.emit()
