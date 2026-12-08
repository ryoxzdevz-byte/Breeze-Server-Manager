"""The data folder and its one-time migration from the old product name."""

from pathlib import Path

from breeze.core import paths


def _fake_appdirs(monkeypatch, current: Path, legacy: Path) -> None:
    def user_data_dir(name, *_args, **_kwargs):
        return str(current if name == paths.APP_NAME else legacy)

    monkeypatch.setattr(paths, "user_data_dir", user_data_dir)


def test_uses_the_breeze_folder(monkeypatch, tmp_path: Path):
    current = tmp_path / "Breeze"
    _fake_appdirs(monkeypatch, current, tmp_path / "old" / "mcsc")
    assert paths.data_dir() == str(current)


def test_moves_the_old_folder_on_first_use(monkeypatch, tmp_path: Path):
    current = tmp_path / "Breeze"
    legacy = tmp_path / "old" / "mcsc"
    (legacy / "config").mkdir(parents=True)
    (legacy / "config" / "user_settings.json").write_text("{}", encoding="utf-8")
    _fake_appdirs(monkeypatch, current, legacy)

    assert paths.data_dir() == str(current)
    assert (current / "config" / "user_settings.json").read_text(encoding="utf-8") == "{}"
    assert not legacy.exists()
    assert not legacy.parent.exists()  # empty author folder removed on Windows


def test_never_overwrites_an_existing_breeze_folder(monkeypatch, tmp_path: Path):
    current = tmp_path / "Breeze"
    legacy = tmp_path / "old" / "mcsc"
    current.mkdir()
    (current / "keep.txt").write_text("new", encoding="utf-8")
    legacy.mkdir(parents=True)
    (legacy / "old.txt").write_text("old", encoding="utf-8")
    _fake_appdirs(monkeypatch, current, legacy)

    assert paths.data_dir() == str(current)
    assert (current / "keep.txt").read_text(encoding="utf-8") == "new"
    assert (legacy / "old.txt").exists()
