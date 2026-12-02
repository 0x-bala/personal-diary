"""Offline-first encrypted local storage, sync state, and Windows Credential Manager token helpers."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import keyring
from keyring.errors import KeyringError

from src.crypto import (
    CryptoError,
    VaultHeader,
    create_vault,
    decrypt_entry_payload,
    encrypt_entry_payload,
    reset_password_with_dek,
    unlock_with_password,
    unlock_with_recovery_key,
)
from src.models import AppConfig, DiaryEntry, html_to_plain_text, now_with_tz_iso


KEYRING_SERVICE = "PersonalDiaryApp"
KEYRING_USERNAME = "github_token"
TRASH_RETENTION_DAYS = 30


def _parse_iso_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt


def trash_days_remaining(
    entry: DiaryEntry,
    now: datetime | None = None,
    retention_days: int = TRASH_RETENTION_DAYS,
) -> int:
    """Return whole days remaining before a trashed entry is permanently purged."""
    deleted_dt = _parse_iso_datetime(entry.deleted_at)
    if deleted_dt is None:
        return retention_days
    current = now if now is not None else datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    elapsed = current - deleted_dt
    remaining = timedelta(days=retention_days) - elapsed
    if remaining.total_seconds() <= 0:
        return 0
    return max(1, remaining.days + (1 if remaining.seconds > 0 else 0))


def get_default_data_dir() -> Path:
    """Return the per-user Windows LocalAppData folder for the diary."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "PersonalDiary"
    return Path.home() / ".personal_diary"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TokenStore:
    """Wrapper around keyring (Windows Credential Manager) for the GitHub PAT."""

    def __init__(self, service: str = KEYRING_SERVICE, username: str = KEYRING_USERNAME) -> None:
        self.service = service
        self.username = username

    def save_token(self, token: str) -> None:
        cleaned = token.strip()
        if not cleaned:
            self.delete_token()
            return
        keyring.set_password(self.service, self.username, cleaned)

    def get_token(self) -> str:
        try:
            token = keyring.get_password(self.service, self.username)
            return token or ""
        except KeyringError:
            return ""

    def delete_token(self) -> None:
        try:
            if keyring.get_password(self.service, self.username) is not None:
                keyring.delete_password(self.service, self.username)
        except KeyringError:
            pass


class DiaryStorage:
    """Manages encrypted diary entries, vault header, configuration, and sync metadata."""

    def __init__(self, base_dir: Path | str | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir else get_default_data_dir()
        self.entries_dir = self.base_dir / "entries"
        self.config_path = self.base_dir / "config.json"
        self.vault_path = self.base_dir / "vault.json"
        self.sync_state_path = self.base_dir / "sync_state.json"

        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.entries_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Vault & Master Password
    # ------------------------------------------------------------------
    def vault_exists(self) -> bool:
        return self.vault_path.is_file()

    def initialize_vault(self, master_password: str) -> tuple[bytes, str]:
        """Create a new vault and return (dek, recovery_key)."""
        header, dek, recovery_key = create_vault(master_password)
        self.save_vault_header(header)
        return dek, recovery_key

    def load_vault_header(self) -> VaultHeader:
        if not self.vault_path.is_file():
            raise CryptoError("Vault has not been initialized yet.")
        data = json.loads(self.vault_path.read_text(encoding="utf-8"))
        return VaultHeader.from_dict(data)

    def save_vault_header(self, header: VaultHeader) -> None:
        self._atomic_write(
            self.vault_path,
            json.dumps(header.to_dict(), indent=2).encode("utf-8"),
        )

    def unlock_password(self, password: str) -> bytes:
        header = self.load_vault_header()
        return unlock_with_password(header, password)

    def unlock_recovery(self, recovery_key: str) -> bytes:
        header = self.load_vault_header()
        return unlock_with_recovery_key(header, recovery_key)

    def change_master_password(self, dek: bytes, new_password: str) -> VaultHeader:
        header = self.load_vault_header()
        updated = reset_password_with_dek(header, dek, new_password)
        self.save_vault_header(updated)
        return updated

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------
    def load_config(self) -> AppConfig:
        if not self.config_path.is_file():
            return AppConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return AppConfig.from_dict(data)
        except (json.JSONDecodeError, OSError, ValueError):
            return AppConfig()

    def save_config(self, config: AppConfig) -> None:
        self._atomic_write(
            self.config_path,
            json.dumps(config.to_dict(), indent=2).encode("utf-8"),
        )

    # ------------------------------------------------------------------
    # Sync State
    # ------------------------------------------------------------------
    def load_sync_state(self) -> dict[str, dict[str, Any]]:
        if not self.sync_state_path.is_file():
            return {}
        try:
            data = json.loads(self.sync_state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def save_sync_state(self, state: dict[str, dict[str, Any]]) -> None:
        self._atomic_write(
            self.sync_state_path,
            json.dumps(state, indent=2, sort_keys=True).encode("utf-8"),
        )

    # ------------------------------------------------------------------
    # Encrypted Entries
    # ------------------------------------------------------------------
    def entry_path(self, entry_id: str) -> Path:
        return self.entries_dir / f"{entry_id}.enc"

    def save_entry(self, dek: bytes, entry: DiaryEntry, mark_dirty: bool = True) -> Path:
        """Encrypt and save an entry locally using an opaque UUID filename."""
        encrypted = encrypt_entry_payload(dek, entry.entry_id, entry.to_dict())
        target = self.entry_path(entry.entry_id)
        self._atomic_write(target, encrypted)

        if mark_dirty:
            state = self.load_sync_state()
            prev = state.get(entry.entry_id, {})
            state[entry.entry_id] = {
                "remote_sha": prev.get("remote_sha"),
                "local_hash": sha256_hex(encrypted),
                "dirty": True,
                "deleted": False,
            }
            self.save_sync_state(state)
        return target

    def save_raw_encrypted_entry(
        self,
        entry_id: str,
        raw_bytes: bytes,
        remote_sha: str | None = None,
        dirty: bool = False,
    ) -> Path:
        """Save pre-encrypted entry bytes (e.g., downloaded from GitHub) and update sync state."""
        target = self.entry_path(entry_id)
        self._atomic_write(target, raw_bytes)
        state = self.load_sync_state()
        state[entry_id] = {
            "remote_sha": remote_sha,
            "local_hash": sha256_hex(raw_bytes),
            "dirty": dirty,
            "deleted": False,
        }
        self.save_sync_state(state)
        return target

    def read_raw_encrypted_entry(self, entry_id: str) -> bytes:
        return self.entry_path(entry_id).read_bytes()

    def load_entry(self, dek: bytes, entry_id: str) -> DiaryEntry:
        raw = self.entry_path(entry_id).read_bytes()
        data = decrypt_entry_payload(dek, raw, expected_entry_id=entry_id)
        return DiaryEntry.from_dict(data)

    def load_all_entries(self, dek: bytes, include_trashed: bool = False) -> list[DiaryEntry]:
        """Decrypt and load local entries, sorted newest first."""
        entries: list[DiaryEntry] = []
        state = self.load_sync_state()
        for path in sorted(self.entries_dir.glob("*.enc")):
            entry_id = path.stem
            if state.get(entry_id, {}).get("deleted"):
                continue
            raw = path.read_bytes()
            data = decrypt_entry_payload(dek, raw, expected_entry_id=entry_id)
            entry = DiaryEntry.from_dict(data)
            if not include_trashed and entry.is_trashed:
                continue
            entries.append(entry)

        entries.sort(key=lambda e: (e.entry_date, e.entry_time, e.updated_at), reverse=True)
        return entries

    def load_trashed_entries(self, dek: bytes) -> list[DiaryEntry]:
        """Decrypt and load all entries currently in Trash, most recently deleted first."""
        trashed = [e for e in self.load_all_entries(dek, include_trashed=True) if e.is_trashed]
        trashed.sort(key=lambda e: e.deleted_at, reverse=True)
        return trashed

    def trash_entry(self, dek: bytes, entry_id: str) -> DiaryEntry:
        """Soft-delete an entry by moving it to the encrypted Trash."""
        entry = self.load_entry(dek, entry_id)
        entry.deleted_at = now_with_tz_iso()
        entry.touch_modified()
        self.save_entry(dek, entry, mark_dirty=True)
        return entry

    def restore_entry(self, dek: bytes, entry_id: str) -> DiaryEntry:
        """Restore an entry from the encrypted Trash back to active entries."""
        entry = self.load_entry(dek, entry_id)
        entry.deleted_at = ""
        entry.touch_modified()
        self.save_entry(dek, entry, mark_dirty=True)
        return entry

    def empty_trash(self, dek: bytes) -> int:
        """Permanently delete all entries currently in Trash."""
        trashed = self.load_trashed_entries(dek)
        for entry in trashed:
            self.delete_entry(entry.entry_id)
        return len(trashed)

    def purge_expired_trash(
        self,
        dek: bytes,
        now: datetime | None = None,
        retention_days: int = TRASH_RETENTION_DAYS,
    ) -> int:
        """Permanently delete trashed entries older than retention_days."""
        current = now if now is not None else datetime.now().astimezone()
        if current.tzinfo is None:
            current = current.astimezone()
        cutoff = current - timedelta(days=retention_days)
        purged = 0
        for entry in self.load_trashed_entries(dek):
            deleted_dt = _parse_iso_datetime(entry.deleted_at)
            if deleted_dt is not None and deleted_dt <= cutoff:
                self.delete_entry(entry.entry_id)
                purged += 1
        return purged

    def delete_entry(self, entry_id: str) -> None:
        """Delete local encrypted entry file and record deletion for GitHub sync."""
        target = self.entry_path(entry_id)
        if target.exists():
            target.unlink()

        state = self.load_sync_state()
        prev = state.get(entry_id, {})
        if prev.get("remote_sha"):
            state[entry_id] = {
                "remote_sha": prev.get("remote_sha"),
                "local_hash": "",
                "dirty": True,
                "deleted": True,
            }
        else:
            state.pop(entry_id, None)
        self.save_sync_state(state)

    def purge_local_deleted(self, entry_id: str) -> None:
        target = self.entry_path(entry_id)
        if target.exists():
            target.unlink()
        state = self.load_sync_state()
        state.pop(entry_id, None)
        self.save_sync_state(state)

    # ------------------------------------------------------------------
    # Search & Filter
    # ------------------------------------------------------------------
    @staticmethod
    def filter_entries(
        entries: list[DiaryEntry],
        keyword: str = "",
        date_from: str = "",
        date_to: str = "",
        mood: str = "",
        tag: str = "",
        selected_date: str = "",
    ) -> list[DiaryEntry]:
        """Filter entries by keyword, date range, mood, tag, or exact calendar date."""
        kw = keyword.strip().lower()
        mood_filter = mood.strip().lower()
        tag_filter = tag.strip().lower().lstrip("#")

        results: list[DiaryEntry] = []
        for entry in entries:
            if selected_date and entry.entry_date != selected_date:
                continue
            if date_from and entry.entry_date < date_from:
                continue
            if date_to and entry.entry_date > date_to:
                continue
            if mood_filter and mood_filter != "all" and entry.mood.lower() != mood_filter:
                continue
            if tag_filter and tag_filter != "all" and tag_filter not in entry.tags:
                continue
            if kw:
                body_text = (
                    html_to_plain_text(entry.content_html)
                    if entry.content_html
                    else " ".join(entry.content_text.split())
                )
                haystack = " ".join(
                    [
                        entry.title.lower(),
                        body_text.lower(),
                        entry.mood.lower(),
                        " ".join(entry.tags),
                    ]
                )
                if kw not in haystack:
                    continue
            results.append(entry)
        return results

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
