"""Mods/plugins browse pages, large cards, icon requests and deferred uninstalls."""

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QSize, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton

from breeze_core import ForgeServer, MohistServer, ServerConfig, ServerType

from breeze.core import modrinth
from breeze.ui.pages import server_addons
from breeze.ui.pages.server_addons import (
    AddonCard,
    AddonIcon,
    ServerInstalledPage,
    ServerModsPage,
    ServerPluginsPage,
)
from breeze.ui.server_events import ServerEvents


def _direct_run_blocking(monkeypatch):
    """Run page tasks immediately, without the async bridge."""
    def fake(fn, *args, **kwargs):
        callback = kwargs.get("on_success")
        work_kwargs = {
            key: value for key, value in kwargs.items()
            if key not in {"progress", "success", "disable", "on_success", "on_error",
                           "show_errors"}
        }
        result = fn(*args, **work_kwargs)
        if callback is not None:
            callback(result)
        return None

    monkeypatch.setattr(server_addons, "run_blocking", fake)


def _png_bytes() -> bytes:
    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    image.fill(0xFF0078C8)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(buffer.data())


class FakeReply(QObject):
    """Minimal QNetworkReply stand-in used by the icon test."""

    def __init__(self, payload: bytes) -> None:
        super().__init__()
        self._payload = QByteArray(payload)
        self.deleted = False

    def error(self) -> int:
        return QNetworkReply.NetworkError.NoError

    def readAll(self) -> QByteArray:
        return QByteArray(self._payload)

    def deleteLater(self) -> None:  # noqa: N802 - Qt API
        self.deleted = True


class FakeManager(QObject):
    """Records requests and finishes them on the next event-loop turn."""

    finished = Signal(object)
    instances: list["FakeManager"] = []

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.requests: list[QNetworkRequest] = []
        self.replies: list[FakeReply] = []
        self.instances.append(self)

    def get(self, request: QNetworkRequest) -> FakeReply:
        self.requests.append(request)
        reply = FakeReply(_png_bytes())
        self.replies.append(reply)
        timer = QTimer(self)  # owned by the manager: no callback after disposal
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.finished.emit(reply))
        timer.start(0)
        return reply


def test_mods_page_shows_popular_two_column_cards_and_adds_immediately(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    FakeManager.instances.clear()
    monkeypatch.setattr(server_addons, "QNetworkAccessManager", FakeManager)
    version = modrinth.AddonVersion(
        "v1", "Mod 1.0", "1.0", "1.21.4", "forge", "mod.jar", "https://cdn.test/mod.jar")
    first = modrinth.AddonResult(
        "first", "First mod", "A short description", downloads=42, project_type="mod",
        icon_url="https://cdn.test/icon.png", image_url="https://cdn.test/featured.png",
        kind="mod", compatible_versions=(version,))
    second = modrinth.AddonResult(
        "second", "Second mod", "Another description", downloads=12, kind="mod")

    popular_calls, search_calls, versions_calls, install_calls = [], [], [], []
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: popular_calls.append((a, kw)) or [first, second])
    monkeypatch.setattr(modrinth, "search", lambda *a, **kw: search_calls.append((a, kw)) or [first, second])
    monkeypatch.setattr(modrinth, "versions", lambda *a, **kw: versions_calls.append((a, kw)) or [version])
    monkeypatch.setattr(modrinth, "install", lambda *a, **kw: install_calls.append((a, kw)) or a[1])

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerModsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.section == "mods"
        assert page.kind == "mod"
        assert not hasattr(page, "tabs")
        assert not hasattr(page, "compatibility_label")
        assert not hasattr(server_addons, "INSTALLED_TAB")
        assert page.search.placeholderText() == "Search mods"

        assert len(popular_calls) == 1
        assert popular_calls[0][0] == (ServerType.PAPER, "1.21.4")
        assert popular_calls[0][1] == {"kind": "mod", "limit": 20}
        assert list(page.rows) == ["first", "second"]
        assert page.page_label.text() == "Page 1"
        assert not page.prev_button.isEnabled()
        assert not page.next_button.isEnabled()
        assert isinstance(page.results_layout, QGridLayout)
        assert page.results_layout.columnCount() >= 4
        assert page.results_layout.itemAtPosition(0, 0).widget() is page.rows["first"]
        assert page.results_layout.itemAtPosition(0, 1).widget() is page.rows["second"]
        assert all(isinstance(card, AddonCard) for card in page.rows.values())

        icon_label = page.rows["first"].findChild(AddonIcon)
        assert icon_label is not None
        assert icon_label.size() == QSize(64, 64)
        assert [button.text() for button in page.findChildren(QPushButton)
                if button.text() == "Add"] == ["Add", "Add"]
        texts = [item.text() for item in page.findChildren(QLabel)
                 if not page.header.isAncestorOf(item)]
        assert "Showing popular mods" in texts
        assert not any("1.21.4" in text or "Paper" in text or "paper" in text
                       for text in texts)

        # The icon actually issued a User-Agent-tagged network request.
        manager = FakeManager.instances[0]
        assert len(manager.requests) == 1
        assert bytes(manager.requests[0].header(
            QNetworkRequest.KnownHeaders.UserAgentHeader)) == modrinth.USER_AGENT.encode()
        assert manager.requests[0].url().toString() == "https://cdn.test/featured.png"
        fallback_pixmap = icon_label.pixmap().cacheKey()
        qtbot.waitUntil(lambda: manager.replies[0].deleted)
        assert icon_label.pixmap().cacheKey() != fallback_pixmap

        page.rows["first"].add_button.click()
        assert len(install_calls) == 1
        called_server, called_version = install_calls[0][0]
        assert called_server is server
        assert (called_version.id, called_version.project_title,
                called_version.source) == ("v1", "First mod", "modrinth")
        assert install_calls[0][1] == {}
        assert versions_calls == []  # compatible_versions[0] was used directly

        page.search.setText("shader")
        page.search_button.click()
        assert search_calls[0][0] == ("shader", ServerType.PAPER, "1.21.4")
        assert search_calls[0][1] == {"kind": "mod", "limit": 20}
        assert page.page_label.text() == "Page 1"  # a new search resets paging
        assert not page.prev_button.isEnabled()
        assert not any("1.21.4" in item.text() for item in page.findChildren(QLabel)
                       if not page.header.isAncestorOf(item))
    finally:
        page.dispose()
        events.close()


def test_browse_pager_uses_offset_twenty_and_resets_on_search(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    calls = []

    def page_results(prefix):
        return [modrinth.AddonResult(f"{prefix}-{index}", f"{prefix} {index}",
                                     "Description", kind="mod")
                for index in range(20)]

    def fake_popular(*_args, **kwargs):
        calls.append(("popular", kwargs))
        return page_results("popular")

    def fake_search(*_args, **kwargs):
        calls.append(("search", kwargs))
        return page_results("search")

    monkeypatch.setattr(modrinth, "popular", fake_popular)
    monkeypatch.setattr(modrinth, "search", fake_search)
    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerModsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.next_button.isEnabled()  # a full page means there may be more
        page.next_button.click()
        assert calls[-1] == ("popular", {"kind": "mod", "limit": 20, "offset": 20})
        assert page.page_label.text() == "Page 2"
        assert page.prev_button.isEnabled()

        page.prev_button.click()
        assert calls[-1] == ("popular", {"kind": "mod", "limit": 20})
        assert page.page_label.text() == "Page 1"
        assert not page.prev_button.isEnabled()

        page.search.setText("shader")
        page.search_button.click()
        assert calls[-1] == ("search", {"kind": "mod", "limit": 20})
        assert page.page_label.text() == "Page 1"

        page.next_button.click()
        assert calls[-1] == ("search", {"kind": "mod", "limit": 20, "offset": 20})
        assert page.page_label.text() == "Page 2"
    finally:
        page.dispose()
        events.close()


def test_installed_addons_are_hidden_until_searched(qtbot, make_server, monkeypatch):
    """Browsing suggests only new projects; an explicit search finds installed ones."""
    _direct_run_blocking(monkeypatch)
    installed = modrinth.AddonResult("ess", "EssentialsX", "Core plugin", kind="plugin")
    fresh = modrinth.AddonResult("vault", "Vault", "Permissions", kind="plugin")
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [installed, fresh])
    monkeypatch.setattr(modrinth, "search", lambda *a, **kw: [installed])
    monkeypatch.setattr(modrinth, "installed", lambda *a, **kw: [
        modrinth.InstalledAddon("EssentialsX.jar", 100,
                                Path("plugins/EssentialsX.jar"))])

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert list(page.rows) == ["vault"]
        assert "installed add-ons hidden" in page.status.text()
        assert "Installed on this server" not in [
            item.text() for item in page.findChildren(QLabel)]

        page.search.setText("Essentials")
        page.search_button.click()
        assert list(page.rows) == ["ess"]
        card = page.rows["ess"]
        assert card.installed is True
        assert card.add_button.text() == "Delete"
        assert card.add_button.objectName() == "DeleteAddonButton"
        assert page.status.text() == "Search results for Essentials"
    finally:
        page.dispose()
        events.close()


def test_plugins_page_add_falls_back_to_versions(qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    result = modrinth.AddonResult("essentials", "Essentials", "Core plugin", kind="plugin")
    version = modrinth.AddonVersion(
        "v1", "Essentials 2.21.0", "2.21.0", "1.21.4", "paper",
        "Essentials.jar", "https://cdn.test/essentials.jar")
    version_calls, install_calls = [], []
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [result])
    monkeypatch.setattr(modrinth, "versions",
                        lambda *a, **kw: version_calls.append((a, kw)) or [version])
    monkeypatch.setattr(modrinth, "install",
                        lambda *a, **kw: install_calls.append((a, kw)) or a[1])

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.section == "plugins"
        assert page.kind == "plugin"
        assert page.search.placeholderText() == "Search plugins"
        assert not any("2.21.0" in button.text()
                       for button in page.findChildren(QPushButton))

        page.rows["essentials"].add_button.click()
        assert version_calls == [
            (("essentials", ServerType.PAPER, "1.21.4"), {"kind": "plugin"})]
        assert len(install_calls) == 1
        called_server, called_version = install_calls[0][0]
        assert called_server is server
        assert (called_version.id, called_version.project_title,
                called_version.source) == ("v1", "Essentials", "modrinth")
        assert install_calls[0][1] == {}
    finally:
        page.dispose()
        events.close()


def test_add_removes_only_the_clicked_card_and_moves_focus_out_of_the_list(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    version = modrinth.AddonVersion(
        "v1", "Plugin 1.0", "1.0", "1.21.4", "paper", "plugin.jar",
        "https://cdn.test/plugin.jar")
    first = modrinth.AddonResult(
        "first", "First", "One", kind="plugin", compatible_versions=(version,))
    second = modrinth.AddonResult(
        "second", "Second", "Two", kind="plugin", compatible_versions=(version,))
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [first, second])
    monkeypatch.setattr(modrinth, "versions", lambda *a, **kw: [version])
    monkeypatch.setattr(modrinth, "install", lambda *a, **kw: a[1])

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    try:
        page.show()
        qtbot.waitExposed(page)
        remaining = page.rows["second"]
        page.rows["first"].add_button.setFocus()
        assert page.focusWidget() is page.rows["first"].add_button
        page.rows["first"].add_button.click()

        assert list(page.rows) == ["second"]
        assert page.focusWidget() is page.folder_button
        assert page.results_layout.count() == 1
        assert page.results_layout.itemAtPosition(0, 0).widget() is remaining
        assert "Added to the server" in page.status.text()
    finally:
        page.dispose()
        events.close()


def test_installed_search_result_has_a_delete_action(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    result = modrinth.AddonResult("ess", "EssentialsX", "Core plugin", kind="plugin")
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [result])
    monkeypatch.setattr(modrinth, "search", lambda *a, **kw: [result])

    server = make_server()
    plugins = server.server_dir / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    jar = plugins / "EssentialsX.jar"
    jar.write_bytes(b"jar")
    monkeypatch.setattr(modrinth, "installed", lambda *a, **kw: [
        modrinth.InstalledAddon(jar.name, jar.stat().st_size, jar)])
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    try:
        page.search.setText("Essentials")
        page.search_button.click()
        card = page.rows["ess"]
        assert card.add_button.text() == "Delete"
        marker = jar.with_name(jar.name + modrinth.PENDING_SUFFIX)
        assert not marker.exists()

        card.add_button.click()
        assert marker.exists()
        assert marker.read_text(encoding="utf-8") == jar.name
        assert "ess" not in page.rows
        assert page.status.text() == f"Queued for removal: {jar.name}"
    finally:
        page.dispose()
        events.close()


def test_empty_browse_pages_use_kind_specific_messages(
        qtbot, make_server, tmp_path, monkeypatch):
    _direct_run_blocking(monkeypatch)
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [])
    forge_path = tmp_path / "forge"
    forge_path.mkdir()
    modded = ForgeServer(ServerConfig("Forge", "1.21.4", ServerType.FORGE,
                                      id="forge", path=forge_path))
    paper = make_server()
    events = ServerEvents(track_registry=False)
    for page_class, server, expected in (
            (ServerModsPage, modded, ("Search mods", "Find mods for this server.")),
            (ServerPluginsPage, paper,
             ("Search plugins", "Find plugins for this server."))):
        page = page_class(server, events)
        qtbot.addWidget(page)
        try:
            texts = [item.text() for item in page.findChildren(QLabel)
                     if not page.header.isAncestorOf(item)]
            assert all(text in texts for text in expected)
            assert not any("1.21.4" in text or "Paper" in text for text in texts)
        finally:
            page.dispose()
    events.close()


def test_browse_page_can_switch_catalog_to_curseforge(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    modrinth_calls, curseforge_calls = [], []
    modrinth_result = modrinth.AddonResult("mr", "Modrinth Mod", "From Modrinth", kind="mod")
    curseforge_result = modrinth.AddonResult(
        "123", "CurseForge Mod", "From CurseForge", kind="mod", source="curseforge")
    monkeypatch.setattr(modrinth, "popular",
                        lambda *a, **kw: modrinth_calls.append((a, kw)) or [modrinth_result])
    monkeypatch.setattr(server_addons.curseforge, "popular",
                        lambda *a, **kw: curseforge_calls.append((a, kw)) or [curseforge_result])

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerModsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.source_combo.currentData() == "modrinth"
        assert list(page.rows) == ["mr"]

        index = page.source_combo.findData("curseforge")
        assert index >= 0
        page.source_combo.setCurrentIndex(index)

        assert len(curseforge_calls) == 1
        assert curseforge_calls[0][0] == (ServerType.PAPER, "1.21.4")
        assert curseforge_calls[0][1] == {"kind": "mod", "limit": 20}
        assert list(page.rows) == ["123"]
        assert page.rows["123"].result.source == "curseforge"
    finally:
        page.dispose()
        events.close()


def test_installed_page_updates_all_available_addons(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    server = make_server()
    plugins = server.server_dir / "plugins"
    plugins.mkdir(parents=True)
    jar = plugins / "example.jar"
    jar.write_bytes(b"old")
    modrinth.write_meta(jar, {
        "project_id": "123", "project_title": "Example", "version_id": "old",
        "file_name": jar.name, "kind": "plugin", "source": "curseforge",
    })
    update = modrinth.AddonVersion(
        "new", "Example 2.0", "2.0", "1.21.4", "paper", jar.name,
        "https://cdn.test/example.jar", kind="plugin", project_id="123",
        source="curseforge")
    version_calls, install_calls = [], []
    monkeypatch.setattr(server_addons.curseforge, "versions",
                        lambda *a, **kw: version_calls.append((a, kw)) or [update])
    monkeypatch.setattr(modrinth, "install",
                        lambda *a, **kw: install_calls.append((a, kw)) or a[1])

    events = ServerEvents(track_registry=False)
    page = ServerInstalledPage(server, events)
    qtbot.addWidget(page)
    try:
        assert version_calls[0][0][0] == "123"
        assert page.update_all_button.isEnabled()
        # Filtering the list must not launch another round of update checks.
        page.search.setText("example")
        assert len(version_calls) == 1
        assert page.update_all_button.isEnabled()
        page.update_all_button.click()

        assert len(install_calls) == 1
        install_server, version = install_calls[0][0]
        assert install_server is server
        assert (version.id, version.project_title, version.source) == (
            "new", "Example", "curseforge")
        assert install_calls[0][1] == {"replace": jar}
        assert page.queue_name.text() == "Updated 1 modifications"
        assert not page.queue_name.isHidden() and not page.queue_hint.isHidden()
    finally:
        page.dispose()
        events.close()


def test_installed_page_lists_both_kinds_and_queues_uninstall(qtbot, monkeypatch, tmp_path):
    path = tmp_path / "mohist"
    (path / "plugins").mkdir(parents=True)
    (path / "mods").mkdir(parents=True)
    plugin = path / "plugins" / "plugin.jar"
    mod = path / "mods" / "mod.zip"
    plugin.write_bytes(b"p" * 1024)
    mod.write_bytes(b"m" * 12)
    server = MohistServer(ServerConfig("Hybrid", "1.21.4", ServerType.MOHIST,
                                       id="hybrid", path=path))
    events = ServerEvents(track_registry=False)
    page = ServerInstalledPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.section == "installed"
        texts = [item.text() for item in page.findChildren(QLabel)]
        assert "Installed modifications" in texts
        assert any("plugin.jar" in text for text in texts)
        assert any("mod.zip" in text for text in texts)
        assert "PLUGIN" in texts and "MOD" in texts
        assert sum(1 for button in page.findChildren(QPushButton)
                   if button.text() == "Uninstall") == 2

        plugin_row = next(row for row in page.findChildren(server_addons.InstalledRow)
                          if row.addon.path == plugin)
        plugin_row.uninstall_button.click()
        marker = plugin.with_name(plugin.name + modrinth.PENDING_SUFFIX)
        assert marker.exists() and plugin.exists()
        assert modrinth.is_pending(plugin)
        texts = [item.text() for item in page.findChildren(QLabel)]
        assert "Queued for removal: plugin.jar" in texts
        assert "Removed when the server restarts or stops." in texts
        assert not page.queue_name.isHidden() and not page.queue_hint.isHidden()
        assert not any("plugin.jar" == text for text in texts)
        assert any("mod.zip" in text for text in texts)

        assert modrinth.flush_uninstalls(server) == [plugin]
        assert not plugin.exists() and not marker.exists()
        assert mod.exists()
    finally:
        page.dispose()
        events.close()


def test_installed_page_is_one_long_searchable_list(qtbot, tmp_path):
    path = tmp_path / "mohist"
    (path / "plugins").mkdir(parents=True)
    for index in range(10):
        (path / "plugins" / f"plugin-{index:02d}.jar").write_bytes(b"p" * 64)
    server = MohistServer(ServerConfig("Hybrid", "1.21.4", ServerType.MOHIST,
                                       id="hybrid", path=path))
    events = ServerEvents(track_registry=False)
    page = ServerInstalledPage(server, events)
    qtbot.addWidget(page)
    try:
        # No pager and no pages: every installed file is listed at once.
        assert not hasattr(page, "next_button")
        assert not hasattr(page, "prev_button")
        # The rows line up with the page padding, like the other sections.
        assert page.rows_layout.contentsMargins().left() == 0
        assert page.rows_layout.contentsMargins().top() == 0
        # Empty update/uninstall notices must not push the list down.
        assert page.queue_name.isHidden() and page.queue_hint.isHidden()
        # Half again as long as the old 360 px field.
        assert page.search.minimumWidth() >= 540
        assert len(page.findChildren(server_addons.InstalledRow)) == 10
        texts = [item.text() for item in page.findChildren(QLabel)]
        assert any("plugin-00.jar" in text for text in texts)
        assert any("plugin-09.jar" in text for text in texts)

        page.search.setText("plugin-03")
        assert len(page.findChildren(server_addons.InstalledRow)) == 1
        assert any("plugin-03.jar" in item.text()
                   for item in page.findChildren(QLabel))

        page.search.setText("nothing-like-this")
        assert len(page.findChildren(server_addons.InstalledRow)) == 0
        assert any("No matching modifications." in item.text()
                   for item in page.findChildren(QLabel))

        page.search.clear()
        assert len(page.findChildren(server_addons.InstalledRow)) == 10
    finally:
        page.dispose()
        events.close()


def test_browse_page_does_not_expose_installed_or_deferred_files(
        qtbot, make_server, monkeypatch):
    """Installed and queued files live only on the Installed page now."""
    _direct_run_blocking(monkeypatch)
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [])
    server = make_server()
    plugins = server.server_dir / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    (plugins / "existing.jar").write_bytes(b"jar")
    queued = plugins / "queued.jar"
    queued.with_name(queued.name + modrinth.INSTALL_PENDING_SUFFIX).write_text("{}",
                                                                               encoding="utf-8")
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    try:
        texts = [item.text() for item in page.findChildren(QLabel)]
        assert not hasattr(page, "installed_layout")
        assert not hasattr(page, "installed_scroll")
        assert not hasattr(page, "manage_button")
        assert "Installed on this server" not in texts
        assert "View all installed" not in [b.text() for b in page.findChildren(QPushButton)]
        assert not any("existing.jar" in text or "queued.jar" in text
                       or "None yet." in text for text in texts)
        assert not page.findChildren(server_addons.InstalledRow)

        # The deferred-install status is still reported, without an installed strip.
        new_jar = plugins / "new.jar"
        new_jar.with_name(new_jar.name + modrinth.INSTALL_PENDING_SUFFIX).write_text(
            "{}", encoding="utf-8")
        page._on_installed(new_jar)  # pylint: disable=protected-access
        assert page.status.text() == (
            "Queued: new.jar will be installed when the server stops or restarts")
        assert "Queued: new.jar" not in [item.text() for item in page.findChildren(QLabel)]
    finally:
        page.dispose()
        events.close()


def test_mods_page_explains_that_a_plugin_server_cannot_load_mods(
        qtbot, make_server, monkeypatch):
    _direct_run_blocking(monkeypatch)
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [])
    server = make_server()  # Paper: plugins only
    events = ServerEvents(track_registry=False)
    page = ServerModsPage(server, events)
    qtbot.addWidget(page)
    requests = []
    page.section_requested.connect(
        lambda server_id, section: requests.append((server_id, section)))
    try:
        assert page.status.text() == (
            "This server loads plugins, not mods. Use the Plugins section.")
        assert page.mismatch_card is not None
        button = next(b for b in page.findChildren(QPushButton)
                      if b.text() == "Plugins")
        assert button is page.mismatch_button
        button.click()
        assert requests == [(server.id, "plugins")]
    finally:
        page.dispose()
        events.close()


def test_plugins_page_explains_that_a_mod_server_cannot_load_plugins(
        qtbot, tmp_path, monkeypatch):
    _direct_run_blocking(monkeypatch)
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [])
    server = ForgeServer(ServerConfig("Forge", "1.21.4", ServerType.FORGE,
                                      id="forge", path=tmp_path))
    events = ServerEvents(track_registry=False)
    page = ServerPluginsPage(server, events)
    qtbot.addWidget(page)
    requests = []
    page.section_requested.connect(
        lambda server_id, section: requests.append((server_id, section)))
    try:
        assert page.mismatch_card is not None
        action = next(b for b in page.findChildren(QPushButton)
                      if b.text() == "Mods")
        assert action is page.mismatch_button
        action.click()
        assert requests == [(server.id, "mods")]
    finally:
        page.dispose()
        events.close()


def _forge_server(tmp_path: Path) -> ForgeServer:
    path = tmp_path / "forge"
    path.mkdir(parents=True, exist_ok=True)
    return ForgeServer(ServerConfig("Forge", "1.21.4", ServerType.FORGE,
                                    id="forge", path=path))


def test_installed_match_crosses_catalogs_by_title_and_file_tokens(tmp_path):
    """A Modrinth-installed jar is recognised as the same CurseForge project."""
    server = _forge_server(tmp_path)
    mods = modrinth.addon_dir(server.config.server_type, server.server_dir, "mod")
    mods.mkdir(parents=True, exist_ok=True)
    jar = mods / "architectury-9.2.14-forge.jar"
    jar.write_bytes(b"jar")
    modrinth.write_meta(jar, {
        "project_id": "architectury-api", "project_title": "Architectury API",
        "source": "modrinth",
    })
    result = modrinth.AddonResult(
        "419699", "Architectury API", "Compatibility layer", kind="mod",
        slug="architectury-api", source="curseforge")

    matches = server_addons._installed_matches(server, "mod", [result])

    assert [addon.file_name for addon in matches["419699"]] == [jar.name]


def test_installed_match_ignores_loader_and_version_suffixes(tmp_path):
    """AppleSkin's jar has 'forge', 'mc1' and version fragments after the name."""
    server = _forge_server(tmp_path)
    mods = modrinth.addon_dir(server.config.server_type, server.server_dir, "mod")
    mods.mkdir(parents=True, exist_ok=True)
    jar = mods / "appleskin-forge-mc1.21-2.5.1.jar"
    jar.write_bytes(b"jar")
    result = modrinth.AddonResult(
        "appleskin", "AppleSkin", "Food info", kind="mod", slug="appleskin")

    matches = server_addons._installed_matches(server, "mod", [result])

    assert [addon.file_name for addon in matches["appleskin"]] == [jar.name]


def test_installed_match_does_not_confuse_a_spinoff_project(tmp_path):
    server = _forge_server(tmp_path)
    mods = modrinth.addon_dir(server.config.server_type, server.server_dir, "mod")
    mods.mkdir(parents=True, exist_ok=True)
    (mods / "create-confectionery-1.21-1.1.0.jar").write_bytes(b"jar")
    result = modrinth.AddonResult(
        "create", "Create", "Build machines", kind="mod", slug="create")

    matches = server_addons._installed_matches(server, "mod", [result])

    assert matches == {}


def test_browse_page_adds_a_local_file_and_reports_its_dependencies(
        qtbot, make_server, tmp_path, monkeypatch):
    _direct_run_blocking(monkeypatch)
    monkeypatch.setattr(modrinth, "popular", lambda *a, **kw: [])
    jar = tmp_path / "local-mod.jar"
    jar.write_bytes(b"jar")
    monkeypatch.setattr(
        server_addons.QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **kw: (str(jar), "")))
    result = server_addons.addon_import.ImportResult(
        file_name=jar.name, title="Local Mod", version="1.0",
        source="modrinth", kind="mod", path=jar, identified=True,
        dependencies=(server_addons.addon_import.DependencyStatus(
            "Fabric API", "installed", "modrinth", "fabric-api.jar"),))
    calls = []
    monkeypatch.setattr(
        server_addons.addon_import, "import_from_file",
        lambda *a, **kw: calls.append((a, kw)) or result)

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerModsPage(server, events)
    qtbot.addWidget(page)
    try:
        assert page.file_button.objectName() == "AddFromFileButton"
        page.file_button.click()
        assert calls and calls[0][0][:2] == (server, str(jar))
        assert calls[0][1] == {"kind": "mod"}
        assert page.status.text() == (
            "Added Local Mod 1.0 · 1 dependencies installed")
    finally:
        page.dispose()
        events.close()


def test_installed_page_adds_from_file_and_refreshes_the_list(
        qtbot, make_server, tmp_path, monkeypatch):
    _direct_run_blocking(monkeypatch)
    source = tmp_path / "downloaded.jar"
    source.write_bytes(b"jar")
    monkeypatch.setattr(
        server_addons.QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **kw: (str(source), "")))

    def fake_import(server, _path, *, kind=None):
        target = server.server_dir / "plugins" / "from-file.jar"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"jar")
        return server_addons.addon_import.ImportResult(
            file_name=target.name, title="From File", version="1.0",
            source="modrinth", kind="plugin", path=target, identified=True)

    monkeypatch.setattr(server_addons.addon_import, "import_from_file", fake_import)

    server = make_server()
    events = ServerEvents(track_registry=False)
    page = ServerInstalledPage(server, events)
    qtbot.addWidget(page)
    try:
        page.file_button.click()
        assert page.queue_name.text() == "Added From File 1.0"
        assert [row.addon.file_name for row in page.rows] == ["from-file.jar"]
    finally:
        page.dispose()
        events.close()
