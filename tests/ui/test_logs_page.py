import os
from types import SimpleNamespace

from mcsc_gui.ui.pages.logs_page import LogsPage


def test_logs_page_lists_files_and_lines_newest_first(qtbot, tmp_path):
    log_dir = tmp_path / "app-logs"
    log_dir.mkdir()
    old = log_dir / "logs_2026-11-28.log"
    old.write_text("older line\n", encoding="utf-8")
    new = log_dir / "logs_2026-11-29.log"
    new.write_text("first\nsecond\n", encoding="utf-8")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))

    page = LogsPage(servers=[], log_dir=log_dir)
    qtbot.addWidget(page)
    try:
        assert [item.name for item in page.files] == [
            "logs_2026-11-29.log", "logs_2026-11-28.log",
        ]
        assert page.count_label.text() == "2 files"
        assert page.viewer.log.toPlainText() == "second\nfirst"
        assert page.selected.path == new
        assert page.rows[new].isChecked()

        page.rows[old].click()
        assert page.selected.path == old
        assert "logs_2026-11-28.log" in page.selection_label.text()
        assert page.viewer.log.toPlainText() == "older line"
    finally:
        page.deleteLater()


def test_latest_button_returns_to_the_live_server_log(qtbot, tmp_path):
    log_dir = tmp_path / "app-logs"
    log_dir.mkdir()
    app = log_dir / "logs_today.log"
    app.write_text("app line\n", encoding="utf-8")
    os.utime(app, (5000, 5000))

    server_dir = tmp_path / "server"
    (server_dir / "logs").mkdir(parents=True)
    latest = server_dir / "logs" / "latest.log"
    latest.write_text("live line\n", encoding="utf-8")
    os.utime(latest, (3000, 3000))
    server = SimpleNamespace(server_dir=server_dir,
                             config=SimpleNamespace(name="Alpha"))

    page = LogsPage(servers=[server], log_dir=log_dir)
    qtbot.addWidget(page)
    try:
        assert page.files[0].path == latest
        assert page.selected.path == latest
        assert page.latest_button.isEnabled()

        page.rows[app].click()
        assert page.selected.path == app

        page.latest_button.click()
        assert page.selected.path == latest
        assert page.rows[latest].isChecked()
        assert page.viewer.log.toPlainText() == "live line"
    finally:
        page.deleteLater()


def test_logs_page_empty_state(qtbot, tmp_path):
    page = LogsPage(servers=[], log_dir=tmp_path / "missing")
    qtbot.addWidget(page)
    try:
        assert page.files == []
        assert "No logs available." in page.viewer.log.toPlainText()
        assert not page.folder_button.isEnabled()
        assert not page.latest_button.isEnabled()
    finally:
        page.deleteLater()
