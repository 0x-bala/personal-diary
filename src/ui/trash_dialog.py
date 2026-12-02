"""Encrypted Trash / Recycle Bin dialog for restoring or permanently deleting soft-deleted entries."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.models import DiaryEntry, format_entry_preview
from src.storage import DiaryStorage, TRASH_RETENTION_DAYS, trash_days_remaining
from src.theme import get_palette, make_icon


class TrashDialog(QDialog):
    """Manage soft-deleted encrypted entries (30-day retention)."""

    def __init__(
        self,
        storage: DiaryStorage,
        dek: bytes,
        theme: str = "dark",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.storage = storage
        self._dek = dek
        self._theme = theme
        self._trashed: list[DiaryEntry] = []
        self.changed = False

        self.setWindowTitle("Trash (30-Day Recycle Bin)")
        self.resize(820, 520)
        self.setMinimumSize(680, 420)

        self._build_ui()
        self._reload_trash()

    def _build_ui(self) -> None:
        p = get_palette(self._theme)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_lbl = QLabel("Encrypted Trash")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")
        sub_lbl = QLabel(
            f"Deleted entries stay encrypted here for {TRASH_RETENTION_DAYS} days before automatic permanent removal."
        )
        sub_lbl.setObjectName("MutedLabel")
        title_box.addWidget(title_lbl)
        title_box.addWidget(sub_lbl)
        header.addLayout(title_box, 1)

        self.empty_btn = QPushButton("Empty Trash")
        self.empty_btn.setObjectName("DangerButton")
        self.empty_btn.setIcon(make_icon("trash", "#FFFFFF"))
        self.empty_btn.clicked.connect(self._empty_trash)
        header.addWidget(self.empty_btn)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(8)

        left_card = QFrame()
        left_card.setObjectName("CardPanel")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        self.count_label = QLabel("0 items in Trash")
        self.count_label.setObjectName("MutedLabel")
        left_layout.addWidget(self.count_label)

        self.trash_list = QListWidget()
        self.trash_list.setWordWrap(True)
        self.trash_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.trash_list.currentRowChanged.connect(self._on_selection_changed)
        left_layout.addWidget(self.trash_list, 1)

        right_card = QFrame()
        right_card.setObjectName("CardPanel")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(14, 14, 14, 14)
        right_layout.setSpacing(8)

        self.preview_title = QLabel("Select an item to preview")
        self.preview_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        self.preview_title.setWordWrap(True)
        right_layout.addWidget(self.preview_title)

        self.preview_meta = QLabel("")
        self.preview_meta.setObjectName("MutedLabel")
        self.preview_meta.setWordWrap(True)
        right_layout.addWidget(self.preview_meta)

        self.preview_body = QTextEdit()
        self.preview_body.setReadOnly(True)
        right_layout.addWidget(self.preview_body, 1)

        action_row = QHBoxLayout()
        self.restore_btn = QPushButton("Restore Entry")
        self.restore_btn.setObjectName("PrimaryButton")
        self.restore_btn.setIcon(make_icon("restore", "#FFFFFF"))
        self.restore_btn.clicked.connect(self._restore_selected)

        self.perm_delete_btn = QPushButton("Delete Permanently")
        self.perm_delete_btn.setObjectName("DangerButton")
        self.perm_delete_btn.setIcon(make_icon("trash", "#FFFFFF"))
        self.perm_delete_btn.clicked.connect(self._permanently_delete_selected)

        action_row.addWidget(self.restore_btn)
        action_row.addWidget(self.perm_delete_btn)
        action_row.addStretch()

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        action_row.addWidget(close_btn)
        right_layout.addLayout(action_row)

        splitter.addWidget(left_card)
        splitter.addWidget(right_card)
        splitter.setSizes([280, 500])
        layout.addWidget(splitter, 1)

        # Keep unused palette reference clean for consistency
        _ = p

    def _reload_trash(self) -> None:
        self._trashed = self.storage.load_trashed_entries(self._dek)
        self.trash_list.clear()
        for entry in self._trashed:
            title = entry.title.strip() or "Untitled"
            days_left = trash_days_remaining(entry)
            days_text = "Expires today" if days_left <= 0 else f"{days_left}d left"
            preview = format_entry_preview(entry.content_html, entry.content_text, max_chars=60)
            item = QListWidgetItem(
                f"{title}\n{entry.entry_date} · {entry.mood} · {days_text}\n{preview}"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry.entry_id)
            self.trash_list.addItem(item)

        n = len(self._trashed)
        self.count_label.setText(f"{n} item{'s' if n != 1 else ''} in Trash")
        self.empty_btn.setEnabled(n > 0)

        if n > 0:
            self.trash_list.setCurrentRow(0)
        else:
            self._clear_preview()

    def _clear_preview(self) -> None:
        self.preview_title.setText("Trash is empty")
        self.preview_meta.setText("Soft-deleted entries will appear here for 30 days.")
        self.preview_body.clear()
        self.restore_btn.setEnabled(False)
        self.perm_delete_btn.setEnabled(False)

    def _selected_entry(self) -> DiaryEntry | None:
        row = self.trash_list.currentRow()
        if 0 <= row < len(self._trashed):
            return self._trashed[row]
        return None

    def _on_selection_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._trashed):
            self._clear_preview()
            return
        entry = self._trashed[row]
        days_left = trash_days_remaining(entry)
        days_text = "Expires today" if days_left <= 0 else f"{days_left} day{'s' if days_left != 1 else ''} remaining"
        tags_str = " ".join(f"#{t}" for t in entry.tags)
        meta = f"{entry.entry_date} · {entry.entry_time} · {entry.mood} · {days_text}"
        if tags_str:
            meta += f"\nTags: {tags_str}"

        self.preview_title.setText(entry.title.strip() or "Untitled Entry")
        self.preview_meta.setText(meta)
        if entry.content_html:
            self.preview_body.setHtml(entry.content_html)
        else:
            self.preview_body.setPlainText(entry.content_text)
        self.restore_btn.setEnabled(True)
        self.perm_delete_btn.setEnabled(True)

    def _restore_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        self.storage.restore_entry(self._dek, entry.entry_id)
        self.changed = True
        self._reload_trash()

    def _permanently_delete_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        title = entry.title.strip() or "Untitled Entry"
        reply = QMessageBox.question(
            self,
            "Delete Permanently",
            f"Permanently delete '{title}'?\n\n"
            "This cannot be undone and will remove it from GitHub on the next sync.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.storage.delete_entry(entry.entry_id)
        self.changed = True
        self._reload_trash()

    def _empty_trash(self) -> None:
        if not self._trashed:
            return
        n = len(self._trashed)
        reply = QMessageBox.question(
            self,
            "Empty Trash",
            f"Permanently delete all {n} item{'s' if n != 1 else ''} in Trash?\n\n"
            "This cannot be undone and will remove them from GitHub on the next sync.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.storage.empty_trash(self._dek)
        self.changed = True
        self._reload_trash()
