"""GitHub REST API cloud sync with private-repo enforcement and conflict preservation."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from typing import Any
import uuid

import requests

from src.crypto import VaultHeader, decrypt_entry_payload
from src.models import DiaryEntry, now_with_tz_iso
from src.storage import DiaryStorage, sha256_hex


GITHUB_API_BASE = "https://api.github.com"


class SyncError(Exception):
    """Base synchronization error."""


class OfflineError(SyncError):
    """Raised when GitHub is unreachable (network offline or timeout)."""


class PublicRepoError(SyncError):
    """Raised when the target GitHub repository is public."""


class AuthSyncError(SyncError):
    """Raised when GitHub credentials or permissions are invalid."""


@dataclass
class SyncResult:
    uploaded: int = 0
    downloaded: int = 0
    deleted_remote: int = 0
    deleted_local: int = 0
    conflicts_preserved: int = 0
    synced_at: str = ""


class GitHubSyncClient:
    """Handles encrypted backup and two-way sync against a private GitHub repository."""

    def __init__(
        self,
        username: str,
        repo: str,
        token: str,
        session: requests.Session | None = None,
        timeout: int = 15,
    ) -> None:
        self.username = username.strip()
        self.repo = repo.strip()
        self._token = token.strip()
        self.timeout = timeout
        self.session = session or requests.Session()

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        if not self.username or not self.repo or not self._token:
            raise AuthSyncError("GitHub username, repository name, and token are required.")
        url = f"{GITHUB_API_BASE}{path}"
        kwargs.setdefault("timeout", self.timeout)
        kwargs["headers"] = {**self._headers(), **kwargs.get("headers", {})}
        try:
            resp = self.session.request(method, url, **kwargs)
        except requests.RequestException as exc:
            raise OfflineError("Unable to reach GitHub. Working offline.") from exc

        if resp.status_code in (401, 403):
            raise AuthSyncError(
                "GitHub authentication failed or token lacks 'Contents: Read and write' permission."
            )
        return resp

    def verify_private_repo(self) -> dict[str, Any]:
        """Verify repository exists and is strictly private. Refuses public repositories."""
        resp = self._request("GET", f"/repos/{self.username}/{self.repo}")
        if resp.status_code == 404:
            raise SyncError(
                f"Repository '{self.username}/{self.repo}' not found or token cannot access it."
            )
        if resp.status_code >= 400:
            raise SyncError(f"GitHub API error ({resp.status_code}) checking repository.")

        data = resp.json()
        if data.get("private") is not True:
            raise PublicRepoError(
                "Sync refused: this GitHub repository is PUBLIC. "
                "Personal Diary only syncs to a PRIVATE repository."
            )
        return data

    def _get_file(self, repo_path: str) -> tuple[bytes, str] | None:
        resp = self._request("GET", f"/repos/{self.username}/{self.repo}/contents/{repo_path}")
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise SyncError(f"Failed to download '{repo_path}' (HTTP {resp.status_code}).")
        data = resp.json()
        content_b64 = data.get("content", "")
        raw = base64.b64decode(content_b64.encode("ascii"))
        return raw, str(data["sha"])

    def _put_file(
        self,
        repo_path: str,
        raw_bytes: bytes,
        message: str,
        sha: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(raw_bytes).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        resp = self._request(
            "PUT",
            f"/repos/{self.username}/{self.repo}/contents/{repo_path}",
            json=payload,
        )
        if resp.status_code == 409:
            raise SyncError("Remote file conflict during upload.")
        if resp.status_code >= 400:
            raise SyncError(f"Failed to upload '{repo_path}' (HTTP {resp.status_code}).")
        data = resp.json()
        return str(data["content"]["sha"])

    def _delete_file(self, repo_path: str, sha: str, message: str) -> None:
        payload = {"message": message, "sha": sha}
        resp = self._request(
            "DELETE",
            f"/repos/{self.username}/{self.repo}/contents/{repo_path}",
            json=payload,
        )
        if resp.status_code == 404:
            return
        if resp.status_code >= 400:
            raise SyncError(f"Failed to delete '{repo_path}' (HTTP {resp.status_code}).")

    def _list_remote_entries(self) -> dict[str, str]:
        """Return mapping of {entry_id: blob_sha} for remote entries/*.enc."""
        resp = self._request("GET", f"/repos/{self.username}/{self.repo}/contents/entries")
        if resp.status_code == 404:
            return {}
        if resp.status_code >= 400:
            raise SyncError(f"Failed to list remote entries (HTTP {resp.status_code}).")
        items = resp.json()
        if not isinstance(items, list):
            return {}
        result: dict[str, str] = {}
        for item in items:
            name = str(item.get("name", ""))
            if item.get("type") == "file" and name.endswith(".enc"):
                entry_id = name[:-4]
                result[entry_id] = str(item["sha"])
        return result

    def sync_vault_header(self, storage: DiaryStorage) -> None:
        """Ensure vault.json exists on GitHub (contains only salts and wrapped random DEKs)."""
        if not storage.vault_exists():
            return
        remote_vault = self._get_file("vault.json")
        if remote_vault is None:
            local_bytes = storage.vault_path.read_bytes()
            self._put_file("vault.json", local_bytes, "Sync encrypted vault metadata")

    def download_vault_header(self) -> VaultHeader | None:
        """Fetch vault.json from GitHub for restoring on a new computer."""
        self.verify_private_repo()
        remote_vault = self._get_file("vault.json")
        if remote_vault is None:
            return None
        raw, _ = remote_vault
        data = json.loads(raw.decode("utf-8"))
        return VaultHeader.from_dict(data)

    def sync(self, storage: DiaryStorage, dek: bytes) -> SyncResult:
        """Run full offline-first two-way sync with conflict preservation."""
        self.verify_private_repo()
        self.sync_vault_header(storage)

        result = SyncResult()
        state = storage.load_sync_state()

        # Ensure any local .enc file missing from sync_state is tracked as dirty
        for path in storage.entries_dir.glob("*.enc"):
            eid = path.stem
            if eid not in state:
                state[eid] = {
                    "remote_sha": None,
                    "local_hash": sha256_hex(path.read_bytes()),
                    "dirty": True,
                    "deleted": False,
                }
        storage.save_sync_state(state)

        remote_entries = self._list_remote_entries()
        all_ids = set(state.keys()) | set(remote_entries.keys())

        for entry_id in sorted(all_ids):
            local_meta = state.get(entry_id)
            remote_sha = remote_entries.get(entry_id)
            repo_path = f"entries/{entry_id}.enc"

            # 1. Entry deleted locally
            if local_meta and local_meta.get("deleted"):
                last_sha = local_meta.get("remote_sha")
                if remote_sha is None:
                    storage.purge_local_deleted(entry_id)
                elif remote_sha == last_sha:
                    self._delete_file(repo_path, remote_sha, "Remove encrypted diary entry")
                    storage.purge_local_deleted(entry_id)
                    result.deleted_remote += 1
                else:
                    # Edited remotely after local delete: keep remote version
                    downloaded = self._get_file(repo_path)
                    if downloaded:
                        raw_remote, new_sha = downloaded
                        decrypt_entry_payload(dek, raw_remote, expected_entry_id=entry_id)
                        storage.save_raw_encrypted_entry(
                            entry_id, raw_remote, remote_sha=new_sha, dirty=False
                        )
                        result.downloaded += 1
                continue

            # 2. Entry exists on remote only (e.g. created on another computer or restore)
            if local_meta is None and remote_sha is not None:
                downloaded = self._get_file(repo_path)
                if downloaded:
                    raw_remote, new_sha = downloaded
                    decrypt_entry_payload(dek, raw_remote, expected_entry_id=entry_id)
                    storage.save_raw_encrypted_entry(
                        entry_id, raw_remote, remote_sha=new_sha, dirty=False
                    )
                    result.downloaded += 1
                continue

            if local_meta is None:
                continue

            is_dirty = bool(local_meta.get("dirty"))
            last_sha = local_meta.get("remote_sha")

            # 3. Local has un-synced changes
            if is_dirty:
                if not storage.entry_path(entry_id).is_file():
                    continue
                local_raw = storage.read_raw_encrypted_entry(entry_id)

                if remote_sha is None:
                    # Brand-new entry or remote was deleted: upload local copy
                    new_sha = self._put_file(repo_path, local_raw, "Sync encrypted diary entry")
                    storage.save_raw_encrypted_entry(
                        entry_id, local_raw, remote_sha=new_sha, dirty=False
                    )
                    result.uploaded += 1
                elif remote_sha == last_sha:
                    # Safe update to existing remote file
                    new_sha = self._put_file(
                        repo_path, local_raw, "Sync encrypted diary entry", sha=remote_sha
                    )
                    storage.save_raw_encrypted_entry(
                        entry_id, local_raw, remote_sha=new_sha, dirty=False
                    )
                    result.uploaded += 1
                else:
                    # Conflict: modified on two computers! Keep both copies.
                    downloaded = self._get_file(repo_path)
                    if downloaded:
                        raw_remote, fetched_sha = downloaded
                        decrypt_entry_payload(dek, raw_remote, expected_entry_id=entry_id)

                        # Preserve local edits under a new entry ID
                        local_dict = decrypt_entry_payload(dek, local_raw, expected_entry_id=entry_id)
                        local_copy = DiaryEntry.from_dict(local_dict)
                        local_copy.entry_id = str(uuid.uuid4())
                        base_title = local_copy.title.strip() or "Untitled Entry"
                        if "(Conflict Copy)" not in base_title:
                            local_copy.title = f"{base_title} (Conflict Copy)"
                        local_copy.touch_modified()

                        storage.save_entry(dek, local_copy, mark_dirty=True)
                        copy_raw = storage.read_raw_encrypted_entry(local_copy.entry_id)
                        copy_sha = self._put_file(
                            f"entries/{local_copy.entry_id}.enc",
                            copy_raw,
                            "Sync encrypted diary entry",
                        )
                        storage.save_raw_encrypted_entry(
                            local_copy.entry_id, copy_raw, remote_sha=copy_sha, dirty=False
                        )

                        # Keep remote entry at original ID
                        storage.save_raw_encrypted_entry(
                            entry_id, raw_remote, remote_sha=fetched_sha, dirty=False
                        )
                        result.conflicts_preserved += 1
                        result.uploaded += 1
                        result.downloaded += 1
                continue

            # 4. Local is clean (not dirty)
            if remote_sha is None:
                if last_sha is not None:
                    # Deleted on another computer
                    storage.purge_local_deleted(entry_id)
                    result.deleted_local += 1
                else:
                    # Local file never uploaded before
                    if storage.entry_path(entry_id).is_file():
                        local_raw = storage.read_raw_encrypted_entry(entry_id)
                        new_sha = self._put_file(repo_path, local_raw, "Sync encrypted diary entry")
                        storage.save_raw_encrypted_entry(
                            entry_id, local_raw, remote_sha=new_sha, dirty=False
                        )
                        result.uploaded += 1
            elif remote_sha != last_sha:
                downloaded = self._get_file(repo_path)
                if downloaded:
                    raw_remote, new_sha = downloaded
                    decrypt_entry_payload(dek, raw_remote, expected_entry_id=entry_id)
                    storage.save_raw_encrypted_entry(
                        entry_id, raw_remote, remote_sha=new_sha, dirty=False
                    )
                    result.downloaded += 1

        result.synced_at = now_with_tz_iso()
        return result
