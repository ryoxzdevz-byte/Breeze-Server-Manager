"""Regression: configuration rows scroll and wrap instead of overlapping."""

from unittest import mock

import pytest
from PySide6.QtCore import Qt

from mcsc_gui.core import server_manager as sm
from mcsc_gui.core.server_prefs import ServerPrefs
from mcsc_gui.ui.pages import server_configuration as config_page
from mcsc_gui.ui.server_events import ServerEvents


@pytest.fixture
def prefs(tmp_path):
    with mock.patch.object(sm, "prefs", ServerPrefs(tmp_path / "prefs.json")), \
            mock.patch.object(sm, "_settings", lambda: {}):
        yield


@pytest.fixture
def events():
    event_source = ServerEvents(track_registry=False)
    yield event_source
    event_source.close()


def many_files(count=40):
    return [(f"very-long-configuration-file-name-{index}.yml", True) for index in range(count)]


def open_page(qtbot, make_server, events, files, size=(700, 380)):
    from mcsc_gui.ui.pages.server_configuration import ServerConfigurationPage

    server = make_server()
    events.attach(server)
    page = ServerConfigurationPage(server, events)
    qtbot.addWidget(page)
    page.resize(*size)
    page.show()
    return page


def test_many_files_get_a_working_vertical_scrollbar(
        qtbot, make_server, events, prefs, monkeypatch):
    files = many_files()
    monkeypatch.setattr(config_page, "visible_config_files",
                        lambda _server, include_missing=True: files)
    page = open_page(qtbot, make_server, events, files)
    try:
        scroll = page.scroll
        qtbot.waitUntil(lambda: scroll.verticalScrollBar().maximum() > 0, timeout=2000)
        assert scroll.objectName() == "ConfigurationScroll"
        assert scroll.widgetResizable()
        assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert "background: transparent" in scroll.styleSheet()
        assert list(page.rows) == [name for name, _enabled in files]

        bar = scroll.verticalScrollBar()
        before = scroll.widget().y()
        bar.setValue(bar.maximum())
        assert bar.value() == bar.maximum()
        assert scroll.widget().y() < before  # content really moved up
    finally:
        page.dispose()


def test_labels_wrap_and_rows_go_before_the_trailing_stretch(
        qtbot, make_server, events, prefs, monkeypatch):
    files = [("an-extremely-long-configuration-file-name-that-must-wrap.yml", True),
             ("hints-can-wrap-too.yml", True)]
    monkeypatch.setattr(config_page, "visible_config_files",
                        lambda _server, include_missing=True: files)
    page = open_page(qtbot, make_server, events, files)
    try:
        for row in page.rows.values():
            assert row.title_label.wordWrap()
            assert row.filename_label.wordWrap()
            assert row.hint_label.wordWrap()
        layout = page._rows_layout  # pylint: disable=protected-access
        assert layout.itemAt(layout.count() - 1).spacerItem() is not None
        indices = [layout.indexOf(row) for row in page.rows.values()]
        assert all(index >= 0 and index < layout.count() - 1 for index in indices)
    finally:
        page.dispose()
