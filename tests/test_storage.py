"""Tests for local encrypted diary storage, search, filtering, and opaque filenames."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from src.models import DiaryEntry, format_entry_preview, html_to_plain_text
from src.storage import DiaryStorage, trash_days_remaining


def test_save_load_update_delete_entry(tmp_path: Path) -> None:
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("TestVaultPass1!")

    entry = DiaryEntry(
        title="Morning Reflection",
        entry_date="2026-12-01",
        entry_time="08:30",
        content_html="<p>Feeling <b>great</b> today.</p>",
        mood="Grateful",
        tags=["morning", "gratitude"],
    )
    saved_path = storage.save_entry(dek, entry)

    # Filename must be opaque UUID.enc, no title/tags leaked
    assert saved_path.name == f"{entry.entry_id}.enc"
    assert "Morning" not in saved_path.name
    assert "gratitude" not in saved_path.name

    # Created and modified timestamps must include timezone offset
    created_dt = datetime.fromisoformat(entry.created_at)
    updated_dt = datetime.fromisoformat(entry.updated_at)
    assert created_dt.tzinfo is not None
    assert updated_dt.tzinfo is not None

    loaded = storage.load_all_entries(dek)
    assert len(loaded) == 1
    assert loaded[0].title == "Morning Reflection"
    assert loaded[0].mood == "Grateful"
    assert loaded[0].tags == ["morning", "gratitude"]
    assert "Feeling great today." in loaded[0].content_text

    # Delete
    storage.delete_entry(entry.entry_id)
    assert storage.load_all_entries(dek) == []


def test_search_and_filter_entries(tmp_path: Path) -> None:
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("TestVaultPass1!")

    e1 = DiaryEntry(
        title="Sunny Walk",
        entry_date="2026-11-28",
        entry_time="09:00",
        content_text="Walked in the park and drank coffee.",
        mood="Happy",
        tags=["outdoors", "coffee"],
    )
    e2 = DiaryEntry(
        title="Late Coding",
        entry_date="2026-12-01",
        entry_time="22:15",
        content_text="Shipped the encrypted diary release.",
        mood="Motivated",
        tags=["coding", "work"],
    )
    storage.save_entry(dek, e1)
    storage.save_entry(dek, e2)

    all_entries = storage.load_all_entries(dek)

    assert len(DiaryStorage.filter_entries(all_entries, keyword="coffee")) == 1
    assert len(DiaryStorage.filter_entries(all_entries, mood="Motivated")) == 1
    assert len(DiaryStorage.filter_entries(all_entries, tag="work")) == 1
    assert len(DiaryStorage.filter_entries(all_entries, selected_date="2026-11-28")) == 1
    assert len(DiaryStorage.filter_entries(all_entries, date_from="2026-12-01", date_to="2026-12-31")) == 1


def test_preview_and_search_exclude_qt_css_and_html(tmp_path: Path) -> None:
    qt_html = (
        '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0//EN" "http://www.w3.org/TR/REC-html40/strict.dtd">'
        "<html><head><meta name=\"qrichtext\" content=\"1\" /><style type=\"text/css\">"
        "p, li { white-space: pre-wrap; } hr { height: 1px; border-width: 0; }"
        "</style></head><body>"
        "<p>First   line<br />with   <b>bold</b>   and <i>italic</i>.</p>"
        "<ul><li>Bullet item</li></ul>"
        "</body></html>"
    )
    plain = html_to_plain_text(qt_html)
    assert plain == "First line with bold and italic. Bullet item"
    assert "white-space" not in plain
    assert "height" not in plain
    assert "<" not in plain

    short_preview = format_entry_preview(qt_html)
    assert short_preview == "First line with bold and italic. Bullet item"
    assert not short_preview.endswith("...")

    long_html = "<p>" + ("word " * 30).strip() + "</p>"
    long_preview = format_entry_preview(long_html)
    assert long_preview.endswith("...")
    assert len(long_preview) <= 83

    assert format_entry_preview("") == "No content"
    assert format_entry_preview("<html><head><style>p { height: 1px; }</style></head><body><p>   </p></body></html>") == "No content"

    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("TestVaultPass1!")
    entry = DiaryEntry(
        title="Morning Entry",
        content_html=qt_html,
        # Simulate an old entry saved with buggy CSS-containing content_text
        content_text="p, li { white-space: pre-wrap; } hr { height: 1px; }",
    )
    assert entry.content_html == qt_html
    storage.save_entry(dek, entry)

    loaded = storage.load_all_entries(dek)
    assert len(DiaryStorage.filter_entries(loaded, keyword="height")) == 0
    assert len(DiaryStorage.filter_entries(loaded, keyword="style")) == 0
    assert len(DiaryStorage.filter_entries(loaded, keyword="bold")) == 1


def test_soft_delete_restore_and_empty_trash(tmp_path: Path) -> None:
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("TestVaultPass1!")

    e1 = DiaryEntry(title="Keep Me", content_text="Active entry.")
    e2 = DiaryEntry(title="Trash Me", content_text="Secret trashed thought.")
    storage.save_entry(dek, e1)
    storage.save_entry(dek, e2)

    # Move e2 to encrypted Trash
    trashed = storage.trash_entry(dek, e2.entry_id)
    assert trashed.is_trashed
    assert datetime.fromisoformat(trashed.deleted_at).tzinfo is not None

    # Active list excludes trashed; Trash list includes it
    active = storage.load_all_entries(dek)
    assert [e.entry_id for e in active] == [e1.entry_id]
    trash_items = storage.load_trashed_entries(dek)
    assert [e.entry_id for e in trash_items] == [e2.entry_id]
    assert trash_days_remaining(trash_items[0]) == 30

    # Encrypted file on disk must not leak deleted_at or plaintext
    raw_bytes = storage.entry_path(e2.entry_id).read_bytes()
    assert b"Secret trashed thought" not in raw_bytes
    assert b"deleted_at" not in raw_bytes

    # Restore e2 back to active
    restored = storage.restore_entry(dek, e2.entry_id)
    assert not restored.is_trashed
    assert restored.deleted_at == ""
    assert len(storage.load_all_entries(dek)) == 2
    assert storage.load_trashed_entries(dek) == []

    # Trash again and empty Trash permanently
    storage.trash_entry(dek, e2.entry_id)
    removed = storage.empty_trash(dek)
    assert removed == 1
    assert storage.load_trashed_entries(dek) == []
    assert not storage.entry_path(e2.entry_id).exists()


def test_trash_auto_purge_after_30_days(tmp_path: Path) -> None:
    storage = DiaryStorage(tmp_path)
    dek, _ = storage.initialize_vault("TestVaultPass1!")

    now = datetime.now().astimezone()
    recent = DiaryEntry(
        title="Deleted 10 days ago",
        content_text="Still within 30-day window.",
        deleted_at=(now - timedelta(days=10)).isoformat(timespec="seconds"),
    )
    expired = DiaryEntry(
        title="Deleted 31 days ago",
        content_text="Should be purged.",
        deleted_at=(now - timedelta(days=31)).isoformat(timespec="seconds"),
    )
    storage.save_entry(dek, recent)
    storage.save_entry(dek, expired)

    assert trash_days_remaining(recent, now=now) == 20
    assert trash_days_remaining(expired, now=now) == 0

    purged_count = storage.purge_expired_trash(dek, now=now)
    assert purged_count == 1
    remaining_trash = storage.load_trashed_entries(dek)
    assert [e.entry_id for e in remaining_trash] == [recent.entry_id]
    assert not storage.entry_path(expired.entry_id).exists()
