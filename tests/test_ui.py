"""Headless Qt UI smoke and workflow tests for every window and dialog."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.models import AppConfig, DiaryEntry
from src.storage import DiaryStorage, TokenStore
from src.ui.lock_dialog import LockDialog
from src.ui.main_window import MainWindow
from src.ui.settings_dialog import SettingsDialog
from src.ui.setup_dialog import SetupDialog
from src.ui.trash_dialog import TrashDialog


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_all_windows_and_dialogs_open_without_crash(tmp_path: Path, monkeypatch) -> None:
    _ensure_qapp()
    storage = DiaryStorage(tmp_path)
    token_store = TokenStore(service="PersonalDiaryTestUnused", username="test")
    monkeypatch.setattr(token_store, "get_token", lambda: "")

    # 1. SetupDialog
    setup_dlg = SetupDialog(storage, token_store)
    assert setup_dlg.windowTitle()
    setup_dlg.close()

    # Initialize vault & sample entries
    dek, _ = storage.initialize_vault("StrongPass123!")
    active_entry = DiaryEntry(title="Active Note", content_text="Hello world.")
    trashed_entry = DiaryEntry(title="Trashed Note", content_text="In the bin.")
    storage.save_entry(dek, active_entry)
    storage.save_entry(dek, trashed_entry)
    storage.trash_entry(dek, trashed_entry.entry_id)

    # 2. LockDialog
    lock_dlg = LockDialog(storage)
    assert lock_dlg.windowTitle()
    lock_dlg.close()

    # 3. MainWindow
    win = MainWindow(storage, token_store, dek)
    assert win.trash_btn.text() == "Trash (1)"
    assert win.entry_list.count() == 1

    # Theme toggle works cleanly
    win._toggle_theme()
    win._toggle_theme()

    # 4. SettingsDialog
    cfg = AppConfig()
    settings_dlg = SettingsDialog(storage, token_store, cfg, dek, win)
    assert settings_dlg.windowTitle()
    settings_dlg.close()

    # 5. TrashDialog (preview & restore)
    trash_dlg = TrashDialog(storage, dek, theme=win.config.theme, parent=win)
    assert trash_dlg.trash_list.count() == 1
    trash_dlg._restore_selected()
    assert trash_dlg.changed is True
    assert trash_dlg.trash_list.count() == 0
    trash_dlg.close()

    win._reload_entries(select_first=True)
    assert win.trash_btn.text() == "Trash"
    assert win.entry_list.count() == 2
    win.close()
