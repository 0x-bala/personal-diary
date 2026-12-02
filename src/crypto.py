"""Cryptographic primitives: scrypt key derivation and AES-256-GCM encryption."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt


SCRYPT_N = 2**15  # 32768
SCRYPT_R = 8
SCRYPT_P = 1
KEY_LEN = 32  # 256-bit AES key
SALT_LEN = 16
NONCE_LEN = 12
VAULT_VERSION = 1

_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class CryptoError(Exception):
    """Raised when encryption, decryption, or key unwrapping fails."""


def _b64e(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def generate_recovery_key() -> str:
    """Generate a high-entropy, human-readable 24-character recovery key."""
    chars = [secrets.choice(_RECOVERY_ALPHABET) for _ in range(24)]
    groups = ["".join(chars[i : i + 4]) for i in range(0, 24, 4)]
    return "-".join(groups)


def normalize_recovery_key(key: str) -> str:
    """Normalize user-entered recovery key (strip spaces/hyphens, uppercase)."""
    cleaned = "".join(ch for ch in key.upper() if ch.isalnum())
    if len(cleaned) != 24:
        return key.strip().upper()
    return "-".join(cleaned[i : i + 4] for i in range(0, 24, 4))


def derive_key_scrypt(
    secret: str,
    salt: bytes,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    """Derive a 256-bit key from a password or recovery key using scrypt."""
    if not secret:
        raise CryptoError("Secret must not be empty.")
    kdf = Scrypt(salt=salt, length=KEY_LEN, n=n, r=r, p=p)
    return kdf.derive(secret.encode("utf-8"))


def _wrap_dek(dek: bytes, secret: str, n: int, r: int, p: int) -> tuple[str, str, str]:
    salt = os.urandom(SALT_LEN)
    kek = derive_key_scrypt(secret, salt, n=n, r=r, p=p)
    nonce = os.urandom(NONCE_LEN)
    wrapped = AESGCM(kek).encrypt(nonce, dek, b"personal-diary-dek-wrap-v1")
    return _b64e(salt), _b64e(nonce), _b64e(wrapped)


def _unwrap_dek(
    secret: str,
    salt_b64: str,
    nonce_b64: str,
    wrapped_b64: str,
    n: int,
    r: int,
    p: int,
) -> bytes:
    try:
        salt = _b64d(salt_b64)
        nonce = _b64d(nonce_b64)
        wrapped = _b64d(wrapped_b64)
        kek = derive_key_scrypt(secret, salt, n=n, r=r, p=p)
        return AESGCM(kek).decrypt(nonce, wrapped, b"personal-diary-dek-wrap-v1")
    except (InvalidTag, ValueError, TypeError) as exc:
        raise CryptoError("Incorrect password or recovery key.") from exc


@dataclass
class VaultHeader:
    """Encrypted key-wrapping metadata stored in vault.json (no plaintext secrets)."""

    version: int
    n: int
    r: int
    p: int
    pw_salt: str
    pw_nonce: str
    wrapped_dek_pw: str
    rec_salt: str
    rec_nonce: str
    wrapped_dek_rec: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "kdf": {"name": "scrypt", "n": self.n, "r": self.r, "p": self.p, "length": KEY_LEN},
            "pw_salt": self.pw_salt,
            "pw_nonce": self.pw_nonce,
            "wrapped_dek_pw": self.wrapped_dek_pw,
            "rec_salt": self.rec_salt,
            "rec_nonce": self.rec_nonce,
            "wrapped_dek_rec": self.wrapped_dek_rec,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VaultHeader":
        kdf = data.get("kdf", {})
        return cls(
            version=int(data.get("version", VAULT_VERSION)),
            n=int(kdf.get("n", SCRYPT_N)),
            r=int(kdf.get("r", SCRYPT_R)),
            p=int(kdf.get("p", SCRYPT_P)),
            pw_salt=str(data["pw_salt"]),
            pw_nonce=str(data["pw_nonce"]),
            wrapped_dek_pw=str(data["wrapped_dek_pw"]),
            rec_salt=str(data["rec_salt"]),
            rec_nonce=str(data["rec_nonce"]),
            wrapped_dek_rec=str(data["wrapped_dek_rec"]),
        )


def create_vault(master_password: str) -> tuple[VaultHeader, bytes, str]:
    """Create a new encrypted vault, returning (header, dek, recovery_key)."""
    if len(master_password) < 6:
        raise CryptoError("Master password must be at least 6 characters long.")
    dek = os.urandom(KEY_LEN)
    recovery_key = generate_recovery_key()
    pw_salt, pw_nonce, wrapped_pw = _wrap_dek(dek, master_password, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    rec_salt, rec_nonce, wrapped_rec = _wrap_dek(dek, recovery_key, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    header = VaultHeader(
        version=VAULT_VERSION,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        pw_salt=pw_salt,
        pw_nonce=pw_nonce,
        wrapped_dek_pw=wrapped_pw,
        rec_salt=rec_salt,
        rec_nonce=rec_nonce,
        wrapped_dek_rec=wrapped_rec,
    )
    return header, dek, recovery_key


def unlock_with_password(header: VaultHeader, master_password: str) -> bytes:
    """Unlock the vault Data Encryption Key using the master password."""
    return _unwrap_dek(
        master_password,
        header.pw_salt,
        header.pw_nonce,
        header.wrapped_dek_pw,
        header.n,
        header.r,
        header.p,
    )


def unlock_with_recovery_key(header: VaultHeader, recovery_key: str) -> bytes:
    """Unlock the vault Data Encryption Key using the recovery key."""
    normalized = normalize_recovery_key(recovery_key)
    return _unwrap_dek(
        normalized,
        header.rec_salt,
        header.rec_nonce,
        header.wrapped_dek_rec,
        header.n,
        header.r,
        header.p,
    )


def reset_password_with_dek(header: VaultHeader, dek: bytes, new_password: str) -> VaultHeader:
    """Re-wrap the existing DEK with a new master password."""
    if len(new_password) < 6:
        raise CryptoError("Master password must be at least 6 characters long.")
    pw_salt, pw_nonce, wrapped_pw = _wrap_dek(dek, new_password, header.n, header.r, header.p)
    return VaultHeader(
        version=header.version,
        n=header.n,
        r=header.r,
        p=header.p,
        pw_salt=pw_salt,
        pw_nonce=pw_nonce,
        wrapped_dek_pw=wrapped_pw,
        rec_salt=header.rec_salt,
        rec_nonce=header.rec_nonce,
        wrapped_dek_rec=header.wrapped_dek_rec,
    )


def encrypt_entry_payload(dek: bytes, entry_id: str, payload: dict[str, Any]) -> bytes:
    """Encrypt an entry dictionary as an opaque AES-256-GCM JSON envelope."""
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    nonce = os.urandom(NONCE_LEN)
    aad = entry_id.encode("utf-8")
    ciphertext = AESGCM(dek).encrypt(nonce, plaintext, aad)
    envelope = {
        "v": VAULT_VERSION,
        "id": entry_id,
        "nonce": _b64e(nonce),
        "ct": _b64e(ciphertext),
    }
    return json.dumps(envelope, separators=(",", ":")).encode("utf-8")


def decrypt_entry_payload(dek: bytes, raw_bytes: bytes, expected_entry_id: str | None = None) -> dict[str, Any]:
    """Decrypt an AES-256-GCM JSON envelope back into an entry dictionary."""
    try:
        envelope = json.loads(raw_bytes.decode("utf-8"))
        entry_id = str(envelope["id"])
        if expected_entry_id and entry_id != expected_entry_id:
            raise CryptoError("Entry ID mismatch in encrypted payload.")
        nonce = _b64d(envelope["nonce"])
        ct = _b64d(envelope["ct"])
        plaintext = AESGCM(dek).decrypt(nonce, ct, entry_id.encode("utf-8"))
        return json.loads(plaintext.decode("utf-8"))
    except CryptoError:
        raise
    except (InvalidTag, KeyError, ValueError, TypeError, UnicodeDecodeError) as exc:
        raise CryptoError("Failed to decrypt entry. Wrong key or corrupted data.") from exc
