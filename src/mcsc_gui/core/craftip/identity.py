"""CraftIP identities: Ed25519 keys, base36 hostnames and challenge signatures.

The algorithm is the CraftIP v1 protocol one: the hostname is the first 20
characters of the base36 SHA-256 of ``"CraftIPServerHost" || public_key``,
plus the configured suffix. The signature covers the same prefix followed by
the 64-byte challenge.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
HOST_PREFIX = b"CraftIPServerHost"
HOSTNAME_LEN = 20
PKCS8_LEN = 83

Challenge = bytes
Signature = bytes

# 83-byte CraftIP PKCS#8 layout: the wrapper written by ring (version 1), the
# 32-byte seed, then the optional public-key field (0x81 0x21 0x00). Keeping the
# exact layout matters because CraftIP keys are shared as hex.
_PKCS8_PREFIX = bytes.fromhex("3051020101300506032b657004220420")
_PKCS8_PUBLIC_PREFIX = bytes.fromhex("812100")


def base36_encode(data: bytes) -> str:
    """Encode bytes as a big-endian base36 integer (same as CraftIP)."""
    digits = [0]
    for byte in data:
        carry = byte
        for index, digit in enumerate(digits):
            value = digit * 256 + carry
            digits[index] = value % 36
            carry = value // 36
        while carry:
            digits.append(carry % 36)
            carry //= 36
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
    return "".join(ALPHABET[d] for d in reversed(digits))


def pkcs8_from_seed(seed: bytes) -> bytes:
    """Wrap a 32-byte Ed25519 seed in the 83-byte CraftIP PKCS#8 format."""
    if len(seed) != 32:
        raise ValueError("An Ed25519 seed must be 32 bytes")
    public = bytes(SigningKey(seed).verify_key)
    return _PKCS8_PREFIX + seed + _PKCS8_PUBLIC_PREFIX + public


def seed_from_pkcs8(pkcs8: bytes) -> bytes:
    """Extract the 32-byte seed from a CraftIP PKCS#8 key."""
    if len(pkcs8) != PKCS8_LEN or not pkcs8.startswith(_PKCS8_PREFIX):
        raise ValueError("Invalid CraftIP key (expected an 83-byte PKCS#8 Ed25519 key)")
    return pkcs8[len(_PKCS8_PREFIX):len(_PKCS8_PREFIX) + 32]


@dataclass(frozen=True)
class PublicKey:
    """CraftIP public key (32 raw Ed25519 bytes)."""

    key: bytes

    def __post_init__(self) -> None:
        if len(self.key) != 32:
            raise ValueError("An Ed25519 public key must be 32 bytes")

    def hostname(self, suffix: str = ".t.craftip.net") -> str:
        digest = hashlib.sha256(HOST_PREFIX + self.key).digest()
        host = base36_encode(digest)[:HOSTNAME_LEN]
        return host + (suffix or "")

    def verify(self, challenge: Challenge, signature: Signature) -> bool:
        try:
            VerifyKey(self.key).verify(HOST_PREFIX + challenge, signature)
            return True
        except (BadSignatureError, ValueError):
            return False


class PrivateKey:
    """CraftIP private key, persisted as 83-byte PKCS#8 hex."""

    def __init__(self, pkcs8: bytes) -> None:
        if len(pkcs8) != PKCS8_LEN:
            raise ValueError("Invalid CraftIP key length")
        self.pkcs8 = bytes(pkcs8)
        self._signing_key = SigningKey(seed_from_pkcs8(self.pkcs8))

    @classmethod
    def generate(cls) -> PrivateKey:
        return cls(pkcs8_from_seed(SigningKey.generate().encode()))

    @classmethod
    def from_hex(cls, value: str) -> PrivateKey:
        try:
            return cls(bytes.fromhex(value.strip()))
        except ValueError as e:
            raise ValueError("Invalid CraftIP key (expected hex)") from e

    def __str__(self) -> str:
        return self.pkcs8.hex()

    def __repr__(self) -> str:
        return "PrivateKey(<redacted>)"

    @property
    def public_key(self) -> PublicKey:
        return PublicKey(bytes(self._signing_key.verify_key))

    def hostname(self, suffix: str = ".t.craftip.net") -> str:
        return self.public_key.hostname(suffix)

    def sign(self, challenge: Challenge) -> Signature:
        if len(challenge) != 64:
            raise ValueError("A CraftIP challenge must be 64 bytes")
        return self._signing_key.sign(HOST_PREFIX + challenge).signature


def create_challenge() -> Challenge:
    """A random 64-byte authentication challenge."""
    return secrets.token_bytes(64)
