import gzip
import os
from types import SimpleNamespace

from mcsc_gui.core import logs


def test_list_log_files_is_newest_first_and_reads_rotated_logs(tmp_path):
    app_dir = tmp_path / "app-logs"
    app_dir.mkdir()
    old = app_dir / "logs_2026-11-28.log"
    old.write_text("old\n", encoding="utf-8")
    new = app_dir / "logs_2026-11-29.log"
    new.write_text("first\nsecond\nthird\n", encoding="utf-8")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))

    server_dir = tmp_path / "server"
    (server_dir / "logs").mkdir(parents=True)
    latest = server_dir / "logs" / "latest.log"
    latest.write_text("a\nb\n", encoding="utf-8")
    rotated = server_dir / "logs" / "2026-11-28-1.log.gz"
    with gzip.open(rotated, "wt", encoding="utf-8") as handle:
        handle.write("gz line\n")
    os.utime(latest, (3000, 3000))
    os.utime(rotated, (1500, 1500))
    server = SimpleNamespace(server_dir=server_dir,
                             config=SimpleNamespace(name="Alpha"))

    files = logs.list_log_files([server], log_dir=app_dir)

    assert [item.name for item in files] == [
        "latest.log", "logs_2026-11-29.log", "2026-11-28-1.log.gz",
        "logs_2026-11-28.log",
    ]
    assert [item.source for item in files] == [
        "Alpha", "Breeze", "Alpha", "Breeze",
    ]
    assert files[1].read_lines() == ["third", "second", "first"]
    assert files[2].read_lines() == ["gz line"]


def test_latest_log_is_listed_before_newer_app_and_rotated_files(tmp_path):
    """A live server log wins the top slot even if another file was touched later."""
    app_dir = tmp_path / "app-logs"
    app_dir.mkdir()
    app = app_dir / "logs_today.log"
    app.write_text("app\n", encoding="utf-8")
    os.utime(app, (5000, 5000))

    server_dir = tmp_path / "server"
    (server_dir / "logs").mkdir(parents=True)
    latest = server_dir / "logs" / "latest.log"
    latest.write_text("live\n", encoding="utf-8")
    rotated = server_dir / "logs" / "2026-11-28-1.log.gz"
    with gzip.open(rotated, "wt", encoding="utf-8") as handle:
        handle.write("old\n")
    os.utime(latest, (3000, 3000))
    os.utime(rotated, (4000, 4000))
    server = SimpleNamespace(server_dir=server_dir,
                             config=SimpleNamespace(name="Alpha"))

    assert [item.name for item in logs.list_log_files([server], log_dir=app_dir)] == [
        "latest.log", "logs_today.log", "2026-11-28-1.log.gz",
    ]


def test_list_log_files_accepts_an_empty_missing_directory(tmp_path):
    assert logs.list_log_files([], log_dir=tmp_path / "missing") == []


def test_list_server_log_files_only_reads_the_given_server(tmp_path):
    app_dir = tmp_path / "app-logs"
    app_dir.mkdir()
    (app_dir / "logs_today.log").write_text("app\n", encoding="utf-8")

    def server(name, with_logs):
        root = tmp_path / name
        root.mkdir()
        if with_logs:
            (root / "logs").mkdir()
            (root / "logs" / "latest.log").write_text(f"{name}\n", encoding="utf-8")
        return SimpleNamespace(server_dir=root, config=SimpleNamespace(name=name))

    alpha = server("alpha", True)
    beta = server("beta", True)
    empty = server("empty", False)

    found = logs.list_server_log_files(alpha)
    assert [item.name for item in found] == ["latest.log"]
    assert found[0].source == "alpha"
    assert found[0].path.parent == alpha.server_dir / "logs"

    # The app log and beta's log never leak into a server's Logs section.
    all_logs = logs.list_log_files([alpha, beta, empty], log_dir=app_dir)
    assert len(all_logs) == 3
    assert logs.list_server_log_files(empty) == []
