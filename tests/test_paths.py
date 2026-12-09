"""The Breeze data folder."""

from pathlib import Path

from breeze.core import paths


def test_uses_the_breeze_folder(monkeypatch, tmp_path: Path):
    current = tmp_path / "Breeze"
    calls = []

    def fake_user_data_dir(name, *args, **kwargs):
        calls.append((name, args, kwargs))
        return str(current)

    monkeypatch.setattr(paths, "user_data_dir", fake_user_data_dir)

    assert paths.data_dir() == str(current)
    # The app name is Breeze and no app-author folder is added.
    assert calls == [(paths.APP_NAME, (False,), {})]


def test_app_name_is_breeze():
    assert paths.APP_NAME == "Breeze"
