"""Small secret-at-rest helper for Breeze.

On Windows the value is protected with the user-scoped DPAPI, so the ciphertext
can only be decrypted by the same Windows user profile. On other platforms we
use the already-declared PyNaCl ``SecretBox`` with a 32-byte local key.

Only opaque, versioned base64 blobs are returned: callers must never write the
plaintext secret to settings files or logs.
"""

from __future__ import annotations

import base64
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

_PREFIX = "v1"
_WINDOWS_KIND = "dpapi"
_FALLBACK_KIND = "nacl"
_ENTROPY = b"crafty-discord-token-v1"
_KEY_BYTES = 32


def _encode(kind: str, payload: bytes) -> str:
    return f"{_PREFIX}:{kind}:{base64.b64encode(payload).decode('ascii')}"


def _decode(blob: str) -> tuple[str, bytes]:
    try:
        version, kind, encoded = blob.split(":", 2)
        if version != _PREFIX:
            raise ValueError
        return kind, base64.b64decode(encoded.encode("ascii"), validate=True)
    except (AttributeError, ValueError) as e:
        raise ValueError("Invalid encrypted secret") from e


# ------------------------------------------------------------------ Windows DPAPI

if sys.platform == "win32":

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_byte))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _PROTECT_ARGS = [ctypes.POINTER(_DataBlob), ctypes.c_wchar_p,
                     ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                     wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    _crypt32.CryptProtectData.argtypes = _PROTECT_ARGS
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = _PROTECT_ARGS
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [wintypes.HANDLE]
    _kernel32.LocalFree.restype = wintypes.HANDLE

    # CRYPTPROTECT_UI_FORBIDDEN: never prompt, even on a server/headless session.
    _FLAGS = 0x00000001

    def _as_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
        buffer = ctypes.create_string_buffer(data, len(data))
        return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer

    def _call_dpapi(function, data: bytes) -> bytes:
        blob, buffer = _as_blob(data)
        entropy, entropy_buffer = _as_blob(_ENTROPY)
        output = _DataBlob()
        ok = function(ctypes.byref(blob), None, ctypes.byref(entropy), None, None,
                      _FLAGS, ctypes.byref(output))
        # Keep the source buffers alive until the OS call has copied them.
        del buffer, entropy_buffer
        if not ok:
            raise OSError(ctypes.get_last_error() or "DPAPI operation failed")
        try:
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            _kernel32.LocalFree(output.pbData)

    def _windows_encrypt(plaintext: bytes) -> bytes:
        return _call_dpapi(_crypt32.CryptProtectData, plaintext)

    def _windows_decrypt(payload: bytes) -> bytes:
        return _call_dpapi(_crypt32.CryptUnprotectData, payload)


# ------------------------------------------------------------------ PyNaCl fallback

def _default_key_path() -> Path:
    from breeze.config import settings as breeze_settings  # pylint: disable=import-outside-toplevel

    return Path(breeze_settings.USER_SETTINGS_PATH) / ".secret.key"


def _load_key(key_path: Path | None) -> bytes:
    path = Path(key_path) if key_path is not None else _default_key_path()
    try:
        key = path.read_bytes()
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        key = os.urandom(_KEY_BYTES)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(key)
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return key
    if len(key) != _KEY_BYTES:
        raise ValueError("Invalid local encryption key")
    return key


def _box(key_path: Path | None):
    from nacl.secret import SecretBox  # pylint: disable=import-outside-toplevel

    return SecretBox(_load_key(key_path))


# ------------------------------------------------------------------ public API

def encrypt(text: str, *, key_path: Path | None = None) -> str:
    """Encrypt ``text`` and return a base64 blob safe to store in JSON."""
    plaintext = text.encode("utf-8")
    if sys.platform == "win32":
        return _encode(_WINDOWS_KIND, _windows_encrypt(plaintext))
    sealed = _box(key_path).encrypt(plaintext)
    return _encode(_FALLBACK_KIND, bytes(sealed))


def decrypt(blob: str, *, key_path: Path | None = None) -> str:
    """Reverse :func:`encrypt`.

    Raises ``ValueError`` when the blob or the local key is invalid; callers
    should treat that as "no usable secret" instead of logging the value.
    """
    kind, payload = _decode(blob)
    if sys.platform == "win32":
        if kind != _WINDOWS_KIND:
            raise ValueError("Unsupported encrypted secret")
        try:
            return _windows_decrypt(payload).decode("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise ValueError("Invalid encrypted secret") from e
    if kind != _FALLBACK_KIND:
        raise ValueError("Unsupported encrypted secret")
    try:
        return _box(key_path).decrypt(payload).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as e:
        # nacl.exceptions.CryptoError derives from Exception, not ValueError.
        raise ValueError("Invalid encrypted secret") from e
