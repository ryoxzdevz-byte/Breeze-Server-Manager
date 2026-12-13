"""Browse/install compatible mods and plugins, and manage deferred removals."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt, QUrl, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from breeze_core import MinecraftServer

from breeze.core import addon_import, curseforge, modrinth
from breeze.core.os_utils import open_file_explorer
from breeze.core.translations import translate as _
from breeze.ui.navigator import INSTALLED, MODS, PLUGINS
from breeze.ui.pages.server_base import ServerPage
from breeze.ui.server_events import ServerEvents
from breeze.ui.tasks import run_blocking
from breeze.ui.theme.icons import icon
from breeze.ui.theme.tokens import TOKENS
from breeze.ui.widgets.card import Card
from breeze.ui.widgets.common import button, label
from breeze.ui.widgets.empty_state import EmptyState
from breeze.ui.widgets.penguin import sweep_from


# Browse: four cards per row, twenty per page. The installed list is a single
# scrolling list with a search box instead of pages.
PAGE_SIZE = 20
GRID_COLUMNS = 4


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)  # disappear from the page tree immediately
            widget.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


def _normal_name(text: str) -> str:
    """Comparison form for a project title/id and an installed file name."""
    return re.sub(r"[^a-z0-9]+", "", str(text).casefold())


def _name_tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", str(text).casefold()) if len(t) >= 3}


# Words that describe the packaging or the loader, not the project itself:
# dropping them lets "Architectury API" match "architectury-9.2.14-forge.jar".
_GENERIC_NAME_TOKENS = frozenset({
    "api", "addon", "addons", "bukkit", "client", "common", "core", "fabric",
    "forge", "jar", "lib", "libs", "library", "mod", "mods", "neoforge",
    "paper", "plugin", "plugins", "port", "quilt", "server", "spigot", "zip",
})

# Version fragments carry no project identity: "mc1", "v2" and plain numbers
# must not stop "AppleSkin" from matching "appleskin-forge-mc1.21-2.5.1.jar".
_VERSION_TOKEN = re.compile(r"^(?:mc|v)?\d")


def _project_tokens(text: str) -> set[str]:
    tokens = _name_tokens(text) - _GENERIC_NAME_TOKENS
    return {token for token in tokens if not _VERSION_TOKEN.match(token)}


def _installed_matches(server: MinecraftServer, kind: str,
                       results: list[modrinth.AddonResult]
                       ) -> dict[str, list[modrinth.InstalledAddon]]:
    """Results already present on disk, with the exact files that matched them."""
    installed = []
    for addon in modrinth.installed(server, kind):
        meta = modrinth.read_meta(addon)
        title = addon.project_title or str(meta.get("project_title") or "")
        installed.append((
            addon, meta,
            _normal_name(title),
            _normal_name(addon.file_name),
            _project_tokens(addon.file_name),
        ))
    matches: dict[str, list[modrinth.InstalledAddon]] = {}
    for result in results:
        slug = str(getattr(result, "slug", "") or "")
        names = {_normal_name(result.id), _normal_name(result.title),
                 _normal_name(slug)}
        names.discard("")
        tokens = _project_tokens(result.title) | _project_tokens(slug)
        result_source = getattr(result, "source", "modrinth")
        found: list[modrinth.InstalledAddon] = []
        for addon, meta, title, file_name, file_tokens in installed:
            meta_pid = str(meta.get("project_id") or meta.get("project") or "")
            meta_source = str(meta.get("source") or "modrinth")
            if meta_pid and meta_pid == result.id and meta_source == result_source:
                found.append(addon)
                continue
            # Same project from the other catalog: ids differ, but the title
            # saved by Breeze is the same.
            if title and title in names:
                found.append(addon)
                continue
            # A jar installed by hand has no sidecar title, so compare the
            # meaningful words. Equality keeps "Create" from claiming
            # "create-confectionery"; loader/version fragments are dropped.
            if tokens and tokens == file_tokens:
                found.append(addon)
                continue
            # All words were generic (e.g. "Fabric API"): fall back to the
            # normalized name, only for names long enough to be specific.
            if (not title and not tokens and not file_tokens
                    and any(len(name) >= 8 and name in file_name for name in names)):
                found.append(addon)
        if found:
            # dedupe preserving order
            seen = set()
            uniq = []
            for addon in found:
                if addon.path not in seen:
                    seen.add(addon.path)
                    uniq.append(addon)
            matches[result.id] = uniq
    return matches


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _import_summary(result: addon_import.ImportResult) -> str:
    """One status line for a file imported by hand, with its dependencies."""
    name = f"{result.title} {result.version}".strip() or result.file_name
    parts = [_("Added {name}", name=name)]
    installed = [d for d in result.dependencies if d.status == "installed"]
    present = [d for d in result.dependencies if d.status == "already"]
    missing = [d for d in result.dependencies if d.status == "missing"]
    if installed:
        parts.append(_("{count} dependencies installed", count=len(installed)))
    if present:
        parts.append(_("{count} already present", count=len(present)))
    if missing:
        parts.append(_("Not found: {names}",
                       names=", ".join(dep.name for dep in missing)))
    if not result.identified:
        parts.append(_("Not found online: the file was added as-is."))
    if result.deferred:
        parts.append(_("Queued until the server stops or restarts."))
    if result.warning:
        parts.append(result.warning)
    return " · ".join(parts)


def _make_pager(on_previous, on_next):
    """Bottom pager shared by the browse and installed pages."""
    row = QHBoxLayout()
    row.setSpacing(TOKENS.spacing.sm)
    previous = button(_("Previous"), "arrow_back")
    previous.setObjectName("PreviousPageButton")
    page_label = label("", "caption")
    page_label.setObjectName("PageLabel")
    next_button = button(_("Next"), "arrow-right")
    next_button.setObjectName("NextPageButton")
    previous.clicked.connect(on_previous)
    next_button.clicked.connect(on_next)
    row.addStretch(1)
    row.addWidget(previous)
    row.addWidget(page_label, 0, Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(next_button)
    row.addStretch(1)
    return row, previous, page_label, next_button


def _set_pager(previous, page_label, next_button, page: int, has_next: bool) -> None:
    previous.setEnabled(page > 1)
    next_button.setEnabled(has_next)
    page_label.setText(_("Page {page}", page=page))


class AddonIcon(QLabel):
    """Project image from Modrinth, with a themed fallback."""

    SIZE = 64

    def __init__(self, result: modrinth.AddonResult,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AddonIcon")
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        fallback = "mod" if result.kind == "mod" else "plugin"
        self.setPixmap(icon(fallback).pixmap(self.SIZE, self.SIZE))
        self._manager: QNetworkAccessManager | None = None
        self._reply: QNetworkReply | None = None

        request_url = QUrl()
        for candidate in (result.image_url, result.icon_url):
            if candidate:
                request_url = QUrl(candidate)
                if request_url.isValid():
                    break
        else:
            return  # no usable image: keep the themed fallback
        request = QNetworkRequest(request_url)
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader,
                          QByteArray(modrinth.USER_AGENT))
        self._manager = QNetworkAccessManager(self)
        self._manager.finished.connect(self._loaded)
        self._reply = self._manager.get(request)  # keep the reply alive until finished

    def _loaded(self, reply: QNetworkReply | None) -> None:
        if reply is None or reply is not self._reply:
            return
        self._reply = None
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                return
            image = QImage.fromData(reply.readAll())
            if image.isNull():
                return
            self.setPixmap(QPixmap.fromImage(image).scaled(
                self.SIZE, self.SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        except (RuntimeError, AttributeError, TypeError):
            # The reply/page may have been destroyed while the request was in flight.
            return
        finally:
            try:
                reply.deleteLater()
            except (RuntimeError, AttributeError):
                pass


class AddonCard(Card):
    """One large vertical result card: image, title, description and Add."""

    add_requested = Signal(object)
    delete_requested = Signal(object)

    def __init__(self, result: modrinth.AddonResult, *, installed: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.md)
        self.setObjectName("AddonCard")
        self.setMinimumWidth(170)
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.result = result
        self.installed = installed
        self.layout_.setSpacing(TOKENS.spacing.xs)
        self.layout_.addWidget(AddonIcon(result), 0, Qt.AlignmentFlag.AlignHCenter)
        title_row = QHBoxLayout()
        title_row.setSpacing(TOKENS.spacing.sm)
        title_row.addWidget(label(result.title, "title", wrap=True), 1)
        if installed:
            badge = label(_("Installed"), "overline")
            badge.setObjectName("InstalledBadge")
            title_row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        self.layout_.addLayout(title_row)
        self.layout_.addWidget(label(result.description, "muted", wrap=True), 1)
        if installed:
            # An installed project stays findable via search, but the action is
            # removal (queued until restart) instead of a dead "Installed" button.
            self.add_button = button(_("Delete"), "delete", variant="danger")
            self.add_button.setObjectName("DeleteAddonButton")
            self.add_button.clicked.connect(
                lambda: self.delete_requested.emit(result))
        else:
            self.add_button = button(_("Add"), "add", variant="primary")
            self.add_button.clicked.connect(
                lambda: self.add_requested.emit(result))
        self.layout_.addWidget(self.add_button)


class InstalledRow(Card):
    """A plugin/mod file already in one of the server folders."""

    uninstall_requested = Signal(object)
    update_requested = Signal(object, object)  # addon, AddonVersion

    def __init__(self, addon: modrinth.InstalledAddon, kind: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=TOKENS.spacing.sm)
        self.setObjectName("InstalledRow")
        self.addon = addon
        self.kind = kind
        self._update_version: modrinth.AddonVersion | None = None
        row = QHBoxLayout()
        row.setSpacing(TOKENS.spacing.md)
        fallback = "mod" if kind == "mod" else "plugin"
        icon_label = QLabel()
        icon_label.setPixmap(icon(fallback).pixmap(24, 24))
        row.addWidget(icon_label)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(TOKENS.spacing.sm)
        self.name_label = label(addon.file_name, "title")
        title_row.addWidget(self.name_label)
        if kind:
            title_row.addWidget(label(_("MOD") if kind == "mod" else _("PLUGIN"), "overline"))
        self.update_badge = label(_("Update available"), "overline")
        self.update_badge.setObjectName("InstalledBadge")
        self.update_badge.setVisible(False)
        title_row.addWidget(self.update_badge)
        title_row.addStretch(1)
        texts.addLayout(title_row)
        self.meta_label = label(_format_size(addon.size), "caption")
        texts.addWidget(self.meta_label)
        row.addLayout(texts, 1)
        self.update_button = button(_("Update"), "download", variant="primary")
        self.update_button.setVisible(False)
        self.update_button.clicked.connect(self._emit_update)
        row.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.uninstall_button = button(_("Uninstall"), "delete", variant="danger")
        self.uninstall_button.clicked.connect(
            lambda: self.uninstall_requested.emit(addon))
        row.addWidget(self.uninstall_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.layout_.addLayout(row)

    def set_update(self, version: modrinth.AddonVersion | None) -> None:
        self._update_version = version
        has = version is not None
        self.update_button.setVisible(has)
        self.update_badge.setVisible(has)
        if has and version is not None:
            self.update_button.setToolTip(_("Update to {version}", version=version.version_number))

    def _emit_update(self) -> None:
        if self._update_version is not None:
            self.update_requested.emit(self.addon, self._update_version)


class ServerBrowseAddonsPage(ServerPage):
    """Shared Modrinth browser for one fixed addon kind (``mod`` or ``plugin``)."""

    kind = ""

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        placeholder = _("Search mods") if self.kind == "mod" else _("Search plugins")
        self.search = QLineEdit()
        self.search.setPlaceholderText(placeholder)
        self.search.setAccessibleName(placeholder)
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", TOKENS.palette.text_muted),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.returnPressed.connect(self.search_addons)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(s.sm)
        toolbar.addWidget(self.search, 1)
        self.search_button = button(_("Search"), "search", variant="primary")
        self.search_button.clicked.connect(self.search_addons)
        toolbar.addWidget(self.search_button)
        self.folder_button = button(_("Open folder"), "folder")
        self.folder_button.clicked.connect(self._open_folder)
        toolbar.addWidget(self.folder_button)
        self.file_button = button(_("Add from file"), "disk_write")
        self.file_button.setObjectName("AddFromFileButton")
        self.file_button.clicked.connect(self._add_from_file)
        toolbar.addWidget(self.file_button)
        # Both catalogs expose the same AddonResult/AddonVersion shape, so the
        # grid, install and update code stay shared; only the backend changes.
        self.source_combo = QComboBox()
        self.source_combo.setObjectName("AddonSourceCombo")
        self.source_combo.setAccessibleName(_("Catalog"))
        self.source_combo.addItem(_("Modrinth"), "modrinth")
        self.source_combo.addItem(_("CurseForge"), "curseforge")
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        toolbar.addWidget(self.source_combo)
        self.body.addLayout(toolbar)

        self.status = label("", "muted", wrap=True)
        self.body.addWidget(self.status)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("AddonsScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea#AddonsScroll, QScrollArea#AddonsScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        # No left inset: the cards line up with the toolbar above (Open folder).
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(s.md)
        self.results_title = label(_("RESULTS"), "overline")
        self.results_widget = QWidget()
        self.results_layout = QGridLayout(self.results_widget)
        self.results_layout.setContentsMargins(0, 0, 0, 0)
        self.results_layout.setSpacing(s.md)
        for column in range(GRID_COLUMNS):
            self.results_layout.setColumnStretch(column, 1)
        content_layout.addWidget(self.results_title)
        content_layout.addWidget(self.results_widget)
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        pager, self.prev_button, self.page_label, self.next_button = _make_pager(
            lambda: self._go_page(-1), lambda: self._go_page(1))
        self.body.addLayout(pager)

        self.rows: dict[str, AddonCard] = {}
        self._installed_by_id: dict[str, list[modrinth.InstalledAddon]] = {}
        self.page = 1
        self._has_next = False
        self._query = ""
        self.mismatch_card: EmptyState | None = None
        self.mismatch_button = None
        self._set_pager()
        self._show_empty_state()
        self._load(popular=True)

    # ------------------------------------------------------------- paging

    def _set_pager(self) -> None:
        _set_pager(self.prev_button, self.page_label, self.next_button,
                   self.page, self._has_next)

    def _go_page(self, delta: int) -> None:
        """Move one page forward/back, reloading the same search/popular list."""
        target = self.page + delta
        if target < 1 or (delta > 0 and not self._has_next):
            return
        self.page = target
        self._set_pager()
        self._load(popular=not self._query, query=self._query)

    # ------------------------------------------------------------- searching

    def _backend(self):
        """Catalog client for the selected source (same API shape)."""
        return curseforge if self.source_combo.currentData() == "curseforge" else modrinth

    def _source_name(self) -> str:
        return self.source_combo.currentText()

    def _source_changed(self, *_args) -> None:
        self.page = 1
        self._load(popular=not self._query, query=self._query)

    def _kind_label(self) -> str:
        return _("mods") if self.kind == "mod" else _("plugins")

    def _open_folder(self) -> None:
        open_file_explorer(modrinth.addon_dir(
            self.server.config.server_type, self.server.server_dir, self.kind))

    def _add_from_file(self) -> None:
        """Install a jar the user already has and resolve what it needs."""
        folder = modrinth.addon_dir(
            self.server.config.server_type, self.server.server_dir, self.kind)
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Add a mod or plugin from a file"),
            str(folder if folder.is_dir() else self.server.server_dir),
            _("Mod and plugin files (*.jar *.zip);;All files (*)"))
        if not path:
            return
        self.status.setText("")
        widgets = [self.search, self.search_button, self.folder_button,
                   self.file_button, self.source_combo,
                   *(card.add_button for card in self.rows.values())]
        run_blocking(
            addon_import.import_from_file, self.server, path, kind=self.kind,
            progress=_("Reading {name}...", name=Path(path).name),
            disable=widgets,
            on_success=self._file_imported,
        )

    def _file_imported(self, result: addon_import.ImportResult) -> None:
        self.status.setText(_import_summary(result))

    def _load(self, *, popular: bool, query: str = "") -> None:
        self._query = "" if popular else query
        self._has_next = False  # last page's fullness is no longer valid
        self._set_pager()
        offset = (self.page - 1) * PAGE_SIZE
        backend = self._backend()
        source = self._source_name()
        if popular:
            self.status.setText(_("Loading the most popular {kind}...",
                                  kind=self._kind_label()))
            fn = backend.popular
            args = (self.server.config.server_type, self.server.version)
            kwargs: dict = {"kind": self.kind, "limit": PAGE_SIZE}
        else:
            self.status.setText(_("Searching {source}...", source=source))
            fn = backend.search
            args = (query, self.server.config.server_type, self.server.version)
            kwargs = {"kind": self.kind, "limit": PAGE_SIZE}
        if offset > 0:
            kwargs["offset"] = offset
        run_blocking(
            fn, *args,
            progress=_("Searching {source}...", source=source),
            disable=[self.search, self.search_button, self.source_combo],
            on_success=self._show_results,
            **kwargs,
        )

    def search_addons(self) -> None:
        query = self.search.text().strip()
        self.page = 1  # every new search (or popular reset) starts over
        if not query:
            self._load(popular=True)
            return
        self._load(popular=False, query=query)

    def _show_empty_state(self) -> None:
        self.mismatch_card = None
        self.mismatch_button = None
        self._has_next = False
        self._set_pager()
        _clear_layout(self.results_layout)
        title = _("Search mods") if self.kind == "mod" else _("Search plugins")
        body = (_("Find mods for this server.") if self.kind == "mod"
                else _("Find plugins for this server."))
        self.results_layout.addWidget(
            EmptyState("puzzle-outline", title, body), 0, 0, 1, GRID_COLUMNS)

    def _kind_mismatch(self) -> str | None:
        """Section to suggest when this fork cannot load the current kind."""
        server_type = self.server.config.server_type
        if modrinth.loaders_for(server_type, self.kind):
            return None
        other = "plugin" if self.kind == "mod" else "mod"
        if not modrinth.loaders_for(server_type, other):
            return None  # e.g. vanilla: neither kind can be loaded
        return PLUGINS if other == "plugin" else MODS

    def _show_kind_mismatch(self, target: str) -> bool:
        """Visible explanation + action instead of a blank/irrelevant result grid."""
        if self.kind == "mod":
            self.status.setText(_(
                "This server loads plugins, not mods. Use the Plugins section."))
            title = _("Mods aren't available here")
            body = _("This server can't load mods. Browse compatible plugins instead.")
            section = _("Plugins")
        else:
            self.status.setText(_(
                "This server loads mods, not plugins. Use the Mods section."))
            title = _("Plugins aren't available here")
            body = _("This server can't load plugins. Browse compatible mods instead.")
            section = _("Mods")
        action = button(section, "arrow-right", variant="primary")
        action.setObjectName("SwitchKindButton")
        action.clicked.connect(lambda: self.go_to(target))
        card = EmptyState("plugin" if target == PLUGINS else "mod", title, body, action)
        card.setObjectName("KindMismatchCard")
        self.mismatch_card = card
        self.mismatch_button = action
        self.results_layout.addWidget(card, 0, 0, 1, GRID_COLUMNS)
        return True

    def _show_results(self, results: list[modrinth.AddonResult]) -> None:
        _clear_layout(self.results_layout)
        self.rows.clear()
        self.mismatch_card = None
        self.mismatch_button = None
        self._has_next = len(results) >= PAGE_SIZE
        self._set_pager()
        self._installed_by_id = _installed_matches(self.server, self.kind, results)
        installed = set(self._installed_by_id)
        # Popular browsing only suggests new projects. A specific search still
        # finds what is already installed, with a Delete action instead of Add.
        visible = [result for result in results
                   if self._query or result.id not in installed]
        if not visible:
            target = self._kind_mismatch()
            if target is None:
                self.status.setText(_("No compatible {kind} found for this server.",
                                      kind=self._kind_label()))
                self._show_empty_state()
            else:
                self._show_kind_mismatch(target)
            self.scroll.verticalScrollBar().setValue(0)
            return
        if self._query:
            self.status.setText(_("Search results for {query}", query=self._query))
        elif installed:
            self.status.setText(_("Showing popular {kind} · installed add-ons hidden",
                                  kind=self._kind_label()))
        else:
            self.status.setText(_("Showing popular {kind}", kind=self._kind_label()))
        for index, result in enumerate(visible[:PAGE_SIZE]):
            card = AddonCard(result, installed=result.id in installed)
            card.add_requested.connect(self._add)
            card.delete_requested.connect(self._delete)
            self.rows[result.id] = card
            self.results_layout.addWidget(
                card, index // GRID_COLUMNS, index % GRID_COLUMNS)
        self.scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------- installing

    def _remove_card(self, result: modrinth.AddonResult) -> None:
        """Drop one result without reloading or moving the scroll position.

        Disabling the focused Add button made Qt walk the tab order down to the
        pager and scroll the area to the bottom. The focus is moved to the
        toolbar before install, and surviving cards are kept in place here.
        """
        card = self.rows.pop(result.id, None)
        if card is None:
            return
        bar = self.scroll.verticalScrollBar()
        value = bar.value()
        widgets: list[QWidget] = []
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not card:
                widgets.append(widget)
        for index, widget in enumerate(widgets):
            self.results_layout.addWidget(
                widget, index // GRID_COLUMNS, index % GRID_COLUMNS)
        card.deleteLater()
        bar.setValue(min(value, bar.maximum()))

    def _add(self, result: modrinth.AddonResult) -> None:
        """Install straight away: no version or loader choice is shown to the user."""
        # Move focus out of the scroll area before its buttons are disabled.
        self.folder_button.setFocus()
        if result.compatible_versions:
            self._install_version(result.compatible_versions[0], result)
            return
        self.status.setText("")
        widgets = [self.search, self.search_button, self.source_combo,
                   *(card.add_button for card in self.rows.values())]
        run_blocking(
            self._backend().versions, result.id, self.server.config.server_type,
            self.server.version, kind=self.kind,
            progress=_("Loading versions..."),
            disable=widgets,
            on_success=lambda versions: self._install_first(versions, result),
        )

    def _install_first(self, versions: list[modrinth.AddonVersion],
                       result: modrinth.AddonResult | None = None) -> None:
        if not versions:
            self.status.setText(_("No compatible version found"))
            return
        self._install_version(versions[0], result)

    def _install_version(self, version: modrinth.AddonVersion,
                         result: modrinth.AddonResult | None = None) -> None:
        self.status.setText("")
        if result is not None:
            # CurseForge files don't carry the project title: keep it in the
            # sidecar so the Installed page and Mod config show a readable name.
            version = replace(
                version,
                project_title=version.project_title or result.title,
                source=version.source or result.source,
                kind=version.kind or self.kind,
            )
        widgets = [self.search, self.search_button, self.source_combo,
                   *(card.add_button for card in self.rows.values())]
        run_blocking(
            modrinth.install, self.server, version,
            progress=_("Installing {name}", name=version.name),
            disable=widgets,
            on_success=lambda path: self._on_installed(path, result),
        )

    def _on_installed(self, path, result: modrinth.AddonResult | None = None) -> None:
        if result is not None:
            self._remove_card(result)
        if modrinth.is_install_pending(path):
            self.status.setText(_(
                "Queued: {name} will be installed when the server stops or restarts",
                name=Path(path).name))
        else:
            self.status.setText(_("Added to the server"))

    def _delete(self, result: modrinth.AddonResult) -> None:
        """Queue removal of an installed add-on found through search."""
        self.folder_button.setFocus()
        addons = self._installed_by_id.get(result.id, ())
        if not addons:
            return
        for addon in addons:
            modrinth.queue_uninstall(self.server, addon)
        self.status.setText(_("Queued for removal: {name}",
                              name=addons[0].file_name))
        self._remove_card(result)
        sweep_from(self, _("Swept away"))


class ServerModsPage(ServerBrowseAddonsPage):
    """Modrinth mods only."""

    section = MODS
    kind = "mod"


class ServerPluginsPage(ServerBrowseAddonsPage):
    """Modrinth plugins only."""

    section = PLUGINS
    kind = "plugin"


class ServerInstalledPage(ServerPage):
    """Installed modifications from both ``plugins/`` and ``mods/``."""

    section = INSTALLED

    def __init__(self, server: MinecraftServer, events: ServerEvents,
                 parent: QWidget | None = None) -> None:
        super().__init__(server, events, parent)
        s = TOKENS.spacing
        title_row = QHBoxLayout()
        title_row.setSpacing(s.md)
        title_row.addWidget(label(_("Installed modifications"), "title"))
        title_row.addStretch(1)
        self.file_button = button(_("Add from file"), "disk_write")
        self.file_button.setObjectName("AddFromFileButton")
        self.file_button.clicked.connect(self._add_from_file)
        title_row.addWidget(self.file_button)
        self.update_all_button = button(_("Update all"), "download", variant="primary")
        self.update_all_button.setObjectName("UpdateAllButton")
        self.update_all_button.clicked.connect(self._update_all)
        self.update_all_button.setEnabled(False)
        title_row.addWidget(self.update_all_button)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search installed modifications"))
        self.search.setAccessibleName(_("Search installed modifications"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", TOKENS.palette.text_muted),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._render_installed)
        self.search.setMinimumWidth(540)
        title_row.addWidget(self.search)
        self.body.addLayout(title_row)

        self.queue_name = label("", "warning", wrap=True)
        self.queue_hint = label("", "caption", wrap=True)
        self.body.addWidget(self.queue_name)
        self.body.addWidget(self.queue_hint)
        # The messages only appear after an update/uninstall: when empty they
        # would still add two rows of dead space above the installed list.
        self._set_queue_message("", "")

        self.scroll = QScrollArea()
        self.scroll.setObjectName("AddonsScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea#AddonsScroll, QScrollArea#AddonsScroll > QWidget > QWidget "
            "{ background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(s.md)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(s.sm)
        content_layout.addWidget(self.rows_widget)
        content_layout.addStretch(1)
        self.scroll.setWidget(content)
        self.body.addWidget(self.scroll, 1)

        self._all_items: list[tuple[str, modrinth.InstalledAddon]] = []
        self._updates: dict[str, modrinth.AddonVersion] = {}
        self.rows: list[InstalledRow] = []
        self.refresh()

    def refresh(self) -> None:
        super().refresh()
        self._reload_installed()

    def _add_from_file(self) -> None:
        """Add a jar the user already has; its manifest decides mod or plugin."""
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Add a mod or plugin from a file"),
            str(self.server.server_dir),
            _("Mod and plugin files (*.jar *.zip);;All files (*)"))
        if not path:
            return
        run_blocking(
            addon_import.import_from_file, self.server, path,
            progress=_("Reading {name}...", name=Path(path).name),
            disable=[self.search, self.update_all_button, self.file_button],
            on_success=self._after_import,
        )

    def _after_import(self, result: addon_import.ImportResult) -> None:
        self._set_queue_message(_import_summary(result), "")
        self.refresh()

    def _reload_installed(self) -> None:
        items: list[tuple[str, modrinth.InstalledAddon]] = []
        # A hybrid (or misconfigured) server can hold both kinds: list them all.
        for kind in ("plugin", "mod"):
            items.extend((kind, addon)
                         for addon in modrinth.installed(self.server, kind))
        self._all_items = items
        self._updates = {}
        self._render_installed()
        # One batched, parallel check instead of a request per row: the old
        # per-row tasks also re-ran on every search keystroke.
        if items:
            self._check_updates()

    def _render_installed(self, *_args) -> None:
        query = self.search.text().strip().casefold()
        items = self._all_items
        if query:
            items = [(kind, addon) for kind, addon in items
                     if query in addon.file_name.casefold()
                     or query in kind.casefold()]
        # Fill the list before repainting: rebuilding rows on every keystroke
        # could otherwise show them resize for a frame.
        self.rows_widget.setUpdatesEnabled(False)
        try:
            _clear_layout(self.rows_layout)
            self.rows.clear()
            self.update_all_button.setEnabled(False)
            if not items:
                self.rows_layout.addWidget(label(
                    _("No matching modifications.") if query
                    else _("No modifications installed."), "muted"))
                return
            for kind, addon in items:
                row = InstalledRow(addon, kind)
                row.uninstall_requested.connect(self._uninstall)
                row.update_requested.connect(self._update)
                version = self._updates.get(str(addon.path))
                if version is not None:
                    row.set_update(version)
                self.rows_layout.addWidget(row)
                self.rows.append(row)
            self.rows_layout.addStretch(1)
        finally:
            self.rows_widget.setUpdatesEnabled(True)
        self._refresh_update_all()

    def _set_queue_message(self, name: str, hint: str) -> None:
        """Show (or hide) the update/uninstall notice above the list."""
        self.queue_name.setText(name)
        self.queue_hint.setText(hint)
        visible = bool(name or hint)
        self.queue_name.setVisible(visible)
        self.queue_hint.setVisible(visible)

    def _refresh_update_all(self) -> None:
        """The bulk action appears as soon as one update is known."""
        has_update = any(row._update_version is not None for row in self.rows)  # noqa: SLF001
        self.update_all_button.setEnabled(has_update)

    def _check_updates(self) -> None:
        """Check every installed add-on in one parallel background task."""
        entries = []
        for kind, addon in self._all_items:
            meta = modrinth.read_meta(addon)
            project_id = str(meta.get("project_id") or "")
            if not project_id:
                continue
            entries.append((
                addon, kind,
                str(meta.get("version_id") or ""),
                str(meta.get("source") or addon.source or "modrinth"),
                project_id,
            ))
        if not entries:
            return
        run_blocking(self._fetch_updates, entries, show_errors=False,
                     on_success=self._apply_updates)

    def _fetch_updates(self, entries) -> dict[str, modrinth.AddonVersion]:
        """Work for :meth:`_check_updates`, run off the UI thread."""

        def latest_version(entry):
            addon, kind, current_version, source, project_id = entry
            backend = curseforge if source == "curseforge" else modrinth
            try:
                versions = backend.versions(
                    project_id, self.server.config.server_type,
                    self.server.version, kind=kind, timeout=8)
            except Exception:  # pylint: disable=broad-exception-caught
                return None
            if not versions:
                return None
            latest = versions[0]
            if current_version and latest.id == current_version:
                return None
            if not current_version and latest.file_name == addon.file_name:
                return None
            return str(addon.path), latest

        updates: dict[str, modrinth.AddonVersion] = {}
        with ThreadPoolExecutor(max_workers=min(8, len(entries))) as pool:
            for result in pool.map(latest_version, entries):
                if result is not None:
                    updates[result[0]] = result[1]
        return updates

    def _apply_updates(self, updates: dict[str, modrinth.AddonVersion]) -> None:
        self._updates.update(updates)
        for row in self.rows:
            version = self._updates.get(str(row.addon.path))
            if version is None:
                continue
            try:
                row.set_update(version)
            except RuntimeError:  # the page was left while checking
                return
        self._refresh_update_all()

    def _update(self, addon: modrinth.InstalledAddon, version: modrinth.AddonVersion) -> None:
        version = replace(
            version,
            project_title=version.project_title or addon.project_title,
            source=version.source or addon.source,
            kind=version.kind or ("mod" if addon.path.parent.name == "mods" else "plugin"),
        )
        run_blocking(modrinth.install, self.server, version, replace=addon.path,
                     progress=_("Updating {name}", name=addon.file_name),
                     on_success=lambda _p: self._after_update(addon))

    def _update_all(self) -> None:
        """Download every available update, then refresh the list once."""
        pairs = [(row.addon, row._update_version) for row in self.rows  # noqa: SLF001
                 if row._update_version is not None]  # noqa: SLF001
        if not pairs:
            return
        self.update_all_button.setEnabled(False)
        run_blocking(
            self._install_updates, pairs,
            progress=_("Updating {count} modifications", count=len(pairs)),
            disable=[self.search, self.update_all_button],
            on_success=self._after_update_all,
        )

    def _install_updates(self, pairs) -> int:
        for addon, version in pairs:
            version = replace(
                version,
                project_title=version.project_title or addon.project_title,
                source=version.source or addon.source,
                kind=version.kind or ("mod" if addon.path.parent.name == "mods" else "plugin"),
            )
            modrinth.install(self.server, version, replace=addon.path)
        return len(pairs)

    def _after_update(self, addon: modrinth.InstalledAddon) -> None:
        self._set_queue_message(
            _("Updated: {name}", name=addon.file_name),
            _("The new version will be applied on restart if the server is running."))
        self.refresh()

    def _after_update_all(self, count: int) -> None:
        self._set_queue_message(
            _("Updated {count} modifications", count=count),
            _("The new versions will be applied on restart if the server is running."))
        self.refresh()

    def _uninstall(self, addon: modrinth.InstalledAddon) -> None:
        modrinth.queue_uninstall(self.server, addon)
        self._set_queue_message(
            _("Queued for removal: {name}", name=addon.file_name),
            _("Removed when the server restarts or stops."))
        self.refresh()  # installed() skips marked files, so the row goes away now
        sweep_from(self, _("Swept away"))
