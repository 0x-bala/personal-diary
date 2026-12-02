"""Tests for scrypt key derivation, AES-256-GCM encryption, and recovery key handling."""

from __future__ import annotations

import json

import pytest

from src.crypto import (
    CryptoError,
    create_vault,
    decrypt_entry_payload,
    encrypt_entry_payload,
    reset_password_with_dek,
    unlock_with_password,
    unlock_with_recovery_key,
)


def test_create_vault_and_unlock_with_password_and_recovery_key() -> None:
    header, dek, recovery_key = create_vault("MySecretPass123!")

    assert len(dek) == 32
    assert len(recovery_key.replace("-", "")) == 24

    unlocked_pw = unlock_with_password(header, "MySecretPass123!")
    assert unlocked_pw == dek

    unlocked_rec = unlock_with_recovery_key(header, recovery_key.lower().replace("-", " "))
    assert unlocked_rec == dek


def test_wrong_password_and_wrong_recovery_key_fail() -> None:
    header, _, _ = create_vault("CorrectHorse99")

    with pytest.raises(CryptoError):
        unlock_with_password(header, "WrongPassword")

    with pytest.raises(CryptoError):
        unlock_with_recovery_key(header, "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF")


def test_password_reset_keeps_same_dek_and_recovery_key() -> None:
    header, dek, recovery_key = create_vault("InitialPass1!")
    updated = reset_password_with_dek(header, dek, "BrandNewPass2!")

    with pytest.raises(CryptoError):
        unlock_with_password(updated, "InitialPass1!")

    assert unlock_with_password(updated, "BrandNewPass2!") == dek
    assert unlock_with_recovery_key(updated, recovery_key) == dek


def test_entry_encryption_roundtrip_and_no_plaintext_leak() -> None:
    _, dek, _ = create_vault("StrongPassword!")
    entry_id = "11111111-2222-3333-4444-555555555555"
    payload = {
        "entry_id": entry_id,
        "title": "Secret Midnight Thoughts",
        "content_text": "Private diary body that must never appear in plaintext.",
        "tags": ["secret", "personal"],
    }

    encrypted = encrypt_entry_payload(dek, entry_id, payload)
    raw_text = encrypted.decode("utf-8")
    assert "Secret Midnight Thoughts" not in raw_text
    assert "Private diary body" not in raw_text
    assert "personal" not in raw_text

    decrypted = decrypt_entry_payload(dek, encrypted, expected_entry_id=entry_id)
    assert decrypted == payload


def test_tampering_or_wrong_entry_id_fails_decryption() -> None:
    _, dek, _ = create_vault("StrongPassword!")
    entry_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    encrypted = encrypt_entry_payload(dek, entry_id, {"title": "Test"})

    # Wrong expected ID (AAD / ID check)
    with pytest.raises(CryptoError):
        decrypt_entry_payload(dek, encrypted, expected_entry_id="00000000-0000-0000-0000-000000000000")

    # Tamper ciphertext
    envelope = json.loads(encrypted.decode("utf-8"))
    ct_chars = list(envelope["ct"])
    ct_chars[0] = "A" if ct_chars[0] != "A" else "B"
    envelope["ct"] = "".join(ct_chars)
    tampered = json.dumps(envelope).encode("utf-8")

    with pytest.raises(CryptoError):
        decrypt_entry_payload(dek, tampered, expected_entry_id=entry_id)
