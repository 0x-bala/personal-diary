"""Data models for diary entries and application settings."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
import html
import re
import uuid
from typing import Any

from PySide6.QtGui import QTextDocument


MOOD_OPTIONS = [
    "Happy",
    "Calm",
    "Grateful",
    "Excited",
    "Reflective",
    "Tired",
    "Anxious",
    "Sad",
    "Motivated",
    "Neutral",
]

_TAG_SPLIT_RE = re.compile(r"[,\s]+")


def now_with_tz_iso() -> str:
    """Return current local timestamp with UTC offset in ISO-8601 format."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def html_to_plain_text(html_text: str) -> str:
    """Convert saved Qt HTML to single-spaced plain text using QTextDocument (no regex)."""
    if not html_text:
        return ""
    doc = QTextDocument()
    doc.setHtml(html_text)
    return " ".join(doc.toPlainText().split())


def format_entry_preview(html_text: str, fallback_text: str = "", max_chars: int = 80) -> str:
    """Build a clean single-line preview (~80 chars) or 'No content' when empty."""
    plain = html_to_plain_text(html_text) if html_text else " ".join(fallback_text.split())
    if not plain:
        return "No content"
    if len(plain) > max_chars:
        return plain[:max_chars].rstrip() + "..."
    return plain


def normalize_tags(tags: list[str] | str) -> list[str]:
    """Normalize tags from string or list into unique lowercase strings."""
    if isinstance(tags, str):
        raw = [part.strip().lstrip("#") for part in _TAG_SPLIT_RE.split(tags)]
    else:
        raw = [str(part).strip().lstrip("#") for part in tags]
    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        if item:
            low = item.lower()
            if low not in seen:
                seen.add(low)
                result.append(low)
    return result


@dataclass
class DiaryEntry:
    """Represents a single encrypted personal diary entry."""

    entry_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = ""
    entry_date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d"))
    entry_time: str = field(default_factory=lambda: datetime.now().strftime("%H:%M"))
    content_html: str = ""
    content_text: str = ""
    mood: str = "Neutral"
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=now_with_tz_iso)
    updated_at: str = field(default_factory=now_with_tz_iso)
    deleted_at: str = ""

    def __post_init__(self) -> None:
        self.tags = normalize_tags(self.tags)
        if self.content_html:
            self.content_text = html_to_plain_text(self.content_html)
        elif self.content_text:
            escaped = html.escape(self.content_text).replace("\n", "<br>")
            self.content_html = f"<p>{escaped}</p>"

    @property
    def is_trashed(self) -> bool:
        """Return True if this entry is currently in the encrypted Trash."""
        return bool(self.deleted_at)

    def touch_modified(self) -> None:
        """Update the last-modified timestamp with local timezone."""
        self.updated_at = now_with_tz_iso()

    def to_dict(self) -> dict[str, Any]:
        """Serialize entry to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DiaryEntry":
        """Deserialize entry from a dictionary."""
        return cls(
            entry_id=str(data.get("entry_id") or uuid.uuid4()),
            title=str(data.get("title", "")),
            entry_date=str(data.get("entry_date") or datetime.now().strftime("%Y-%m-%d")),
            entry_time=str(data.get("entry_time") or datetime.now().strftime("%H:%M")),
            content_html=str(data.get("content_html", "")),
            content_text=str(data.get("content_text", "")),
            mood=str(data.get("mood") or "Neutral"),
            tags=normalize_tags(data.get("tags", [])),
            created_at=str(data.get("created_at") or now_with_tz_iso()),
            updated_at=str(data.get("updated_at") or now_with_tz_iso()),
            deleted_at=str(data.get("deleted_at") or ""),
        )


@dataclass
class AppConfig:
    """Non-secret application configuration saved locally."""

    theme: str = "dark"
    auto_lock_minutes: int = 5
    github_username: str = ""
    github_repo: str = ""
    sync_enabled: bool = False
    last_sync_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        return cls(
            theme=str(data.get("theme", "dark")),
            auto_lock_minutes=max(1, int(data.get("auto_lock_minutes", 5))),
            github_username=str(data.get("github_username", "")),
            github_repo=str(data.get("github_repo", "")),
            sync_enabled=bool(data.get("sync_enabled", False)),
            last_sync_at=str(data.get("last_sync_at", "")),
        )
