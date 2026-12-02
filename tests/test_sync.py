"""Tests for GitHub REST API sync, public-repo refusal, restore, and conflict preservation."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import requests

from src.github_sync import AuthSyncError, GitHubSyncClient, OfflineError, PublicRepoError
from src.models import DiaryEntry
from src.storage import DiaryStorage


class FakeResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class FakeGitHubServer:
    """In-memory simulation of GitHub's Repo & Contents REST API."""

    def __init__(self, private: bool = True, offline: bool = False) -> None:
        self.private = private
        self.offline = offline
        self.files: dict[str, dict[str, Any]] = {}
        self.commit_messages: list[str] = []

    @staticmethod
    def _blob_sha(raw: bytes) -> str:
        return hashlib.sha1(raw).hexdigest()

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        if self.offline:
            raise requests.ConnectionError("Simulated offline network")

        headers = kwargs.get("headers", {})
        if headers.get("Authorization") != "Bearer valid-token":
            return FakeResponse(401, {"message": "Bad credentials"})

        # /repos/{owner}/{repo}
        if url.endswith("/repos/alice/diary-vault"):
            return FakeResponse(200, {"private": self.private, "full_name": "alice/diary-vault"})

        prefix = "/repos/alice/diary-vault/contents/"
        idx = url.find(prefix)
        if idx == -1:
            return FakeResponse(404, {"message": "Not Found"})

        repo_path = url[idx + len(prefix) :]

        if method == "GET":
            if repo_path == "entries":
                items = [
                    {
                        "name": path.split("/", 1)[1],
                        "path": path,
                        "type": "file",
                        "sha": meta["sha"],
                    }
                    for path, meta in sorted(self.files.items())
                    if path.startswith("entries/")
                ]
                if not items:
                    return FakeResponse(404, {"message": "Not Found"})
                return FakeResponse(200, items)

            meta = self.files.get(repo_path)
            if not meta:
                return FakeResponse(404, {"message": "Not Found"})
            return FakeResponse(
                200,
                {
                    "sha": meta["sha"],
                    "content": base64.b64encode(meta["content"]).decode("ascii"),
                },
            )

        if method == "PUT":
            body = kwargs.get("json", {})
            self.commit_messages.append(body.get("message", ""))
            existing = self.files.get(repo_path)
            if existing and body.get("sha") != existing["sha"]:
                return FakeResponse(409, {"message": "SHA mismatch"})
            raw = base64.b64decode(body["content"].encode("ascii"))
            sha = self._blob_sha(raw)
            self.files[repo_path] = {"content": raw, "sha": sha}
            return FakeResponse(200, {"content": {"sha": sha}})

        if method == "DELETE":
            body = kwargs.get("json", {})
            self.commit_messages.append(body.get("message", ""))
            existing = self.files.get(repo_path)
            if not existing:
                return FakeResponse(404, {"message": "Not Found"})
            if body.get("sha") != existing["sha"]:
                return FakeResponse(409, {"message": "SHA mismatch"})
            del self.files[repo_path]
            return FakeResponse(200, {})

        return FakeResponse(405, {})


def test_refuses_public_repository(tmp_path: Path) -> None:
    server = FakeGitHubServer(private=False)
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("Password123!")

    client = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    with pytest.raises(PublicRepoError):
        client.sync(storage, dek)


def test_invalid_token_and_offline_errors(tmp_path: Path) -> None:
    server = FakeGitHubServer(private=True)
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("Password123!")

    bad_client = GitHubSyncClient("alice", "diary-vault", "wrong-token", session=server)  # type: ignore[arg-type]
    with pytest.raises(AuthSyncError):
        bad_client.sync(storage, dek)

    server.offline = True
    offline_client = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    with pytest.raises(OfflineError):
        offline_client.sync(storage, dek)


def test_upload_and_restore_on_new_computer_with_no_metadata_leak(tmp_path: Path) -> None:
    server = FakeGitHubServer(private=True)
    pc1 = DiaryStorage(tmp_path / "pc1")
    dek1, _ = pc1.initialize_vault("MasterPass1!")

    entry = DiaryEntry(
        title="Top Secret Diary Title",
        content_text="Nobody should read this on GitHub.",
        mood="Calm",
        tags=["private-tag"],
    )
    pc1.save_entry(dek1, entry)

    client1 = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    res1 = client1.sync(pc1, dek1)
    assert res1.uploaded == 1

    # Verify filenames and commit messages contain zero diary titles, tags, or content
    for path in server.files:
        assert "Top Secret" not in path
        assert "private-tag" not in path
    for msg in server.commit_messages:
        assert "Top Secret" not in msg
        assert "private-tag" not in msg
        assert "Nobody" not in msg

    # Restore on a brand-new computer (pc2)
    pc2 = DiaryStorage(tmp_path / "pc2")
    client2 = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    header2 = client2.download_vault_header()
    assert header2 is not None
    pc2.save_vault_header(header2)
    dek2 = pc2.unlock_password("MasterPass1!")
    res2 = client2.sync(pc2, dek2)
    assert res2.downloaded == 1

    restored = pc2.load_all_entries(dek2)
    assert len(restored) == 1
    assert restored[0].title == "Top Secret Diary Title"
    assert restored[0].tags == ["private-tag"]


def test_conflict_preserves_both_copies(tmp_path: Path) -> None:
    server = FakeGitHubServer(private=True)
    pc1 = DiaryStorage(tmp_path / "pc1")
    dek1, _ = pc1.initialize_vault("SharedPass1!")

    original = DiaryEntry(
        title="Shared Day",
        content_text="Initial thought",
        mood="Neutral",
    )
    pc1.save_entry(dek1, original)

    client1 = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    client1.sync(pc1, dek1)

    # PC2 restores initial state
    pc2 = DiaryStorage(tmp_path / "pc2")
    client2 = GitHubSyncClient("alice", "diary-vault", "valid-token", session=server)  # type: ignore[arg-type]
    header2 = client2.download_vault_header()
    assert header2 is not None
    pc2.save_vault_header(header2)
    dek2 = pc2.unlock_password("SharedPass1!")
    client2.sync(pc2, dek2)

    # Both PCs go offline and edit the SAME entry differently
    e_pc1 = pc1.load_entry(dek1, original.entry_id)
    e_pc1.content_text = "Edited on PC 1"
    e_pc1.content_html = "<p>Edited on PC 1</p>"
    pc1.save_entry(dek1, e_pc1)

    e_pc2 = pc2.load_entry(dek2, original.entry_id)
    e_pc2.content_text = "Edited on PC 2"
    e_pc2.content_html = "<p>Edited on PC 2</p>"
    pc2.save_entry(dek2, e_pc2)

    # PC2 syncs first
    client2.sync(pc2, dek2)

    # PC1 syncs second -> conflict must preserve BOTH copies!
    res1 = client1.sync(pc1, dek1)
    assert res1.conflicts_preserved == 1

    pc1_entries = pc1.load_all_entries(dek1)
    assert len(pc1_entries) == 2
    texts = {e.content_text for e in pc1_entries}
    titles = {e.title for e in pc1_entries}
    assert texts == {"Edited on PC 1", "Edited on PC 2"}
    assert "Shared Day (Conflict Copy)" in titles

    # PC2 syncs again and also receives the preserved conflict copy
    client2.sync(pc2, dek2)
    pc2_entries = pc2.load_all_entries(dek2)
    assert len(pc2_entries) == 2
