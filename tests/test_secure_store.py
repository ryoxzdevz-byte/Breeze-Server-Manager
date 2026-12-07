"""Encrypted local secrets: opaque blobs and working round-trips."""

import pytest

from mcsc_gui.core import secure_store


def test_secret_round_trip_is_not_plaintext(tmp_path, monkeypatch):
    monkeypatch.setattr(secure_store, "_default_key_path", lambda: tmp_path / ".secret.key")
    token = "MTIzNDU2Nzg5.McScRuGe.Xyz123"

    blob = secure_store.encrypt(token, key_path=tmp_path / ".secret.key")

    assert token not in blob
    assert blob.startswith("v1:")
    assert secure_store.decrypt(blob, key_path=tmp_path / ".secret.key") == token


def test_invalid_blob_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        secure_store.decrypt("not-a-secret", key_path=tmp_path / ".secret.key")
