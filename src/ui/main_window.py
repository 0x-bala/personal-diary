"""Main PySide6 Personal Diary window with sidebar calendar, entry list, rich editor, PDF export, and background GitHub sync."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (
    QDate,
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    QThread,
    QTime,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextListFormat
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from src.github_sync import AuthSyncError, GitHubSyncClient, OfflineError, PublicRepoError, SyncError, SyncResult
from src.models import (
    AppConfig,
    DiaryEntry,
    MOOD_OPTIONS,
    format_entry_preview,
    html_to_plain_text,
    normalize_tags,
)
from src.pdf_export import export_entries_to_pdf
from src.storage import DiaryStorage, TRASH_RETENTION_DAYS, TokenStore
from src.theme import build_stylesheet, get_palette, make_icon
from src.ui.settings_dialog import SettingsDialog
from src.ui.trash_dialog import TrashDialog


class SyncWorker(QThread):
    """Background thread running GitHub sync without blocking the UI."""

    finished_ok = Signal(object)
    failed = Signal(str, str)  # (status_label, detail_message)

    def __init__(
        self,
        storage: DiaryStorage,
        dek: bytes,
        username: str,
        repo: str,
        token: str,
    ) -> None:
        super().__init__()
        self.storage = storage
        self.dek = dek
        self.username = username
        self.repo = repo
        self.token = token

    def run(self) -> None:
        try:
            client = GitHubSyncClient(self.username, self.repo, self.token)
            result = client.sync(self.storage, self.dek)
            self.finished_ok.emit(result)
        except OfflineError as exc:
            self.failed.emit("Offline", str(exc))
        except (PublicRepoError, AuthSyncError, SyncError) as exc:
            self.failed.emit("Error", str(exc))
        except Exception as exc:  # pragma: no cover - defensive UI guard
            self.failed.emit("Error", f"Unexpected sync error: {exc}")


class InactivityFilter(QObject):
    """Global event filter to reset the auto-lock timer on user input."""

    activity_detected = Signal()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.KeyPress,
            QEvent.Type.Wheel,
        ):
            self.activity_detected.emit()
        return super().eventFilter(watched, event)


class MainWindow(QMainWindow):
    """Primary Personal Diary application window."""

    lock_requested = Signal()

    def __init__(
        self,
        storage: DiaryStorage,
        token_store: TokenStore,
        dek: bytes,
        on_lock_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.storage = storage
        self.token_store = token_store
        self._dek: bytes | None = dek
        self._on_lock_callback = on_lock_callback
        self.config: AppConfig = self.storage.load_config()

        self._entries: list[DiaryEntry] = []
        self._filtered_entries: list[DiaryEntry] = []
        self._current_entry: DiaryEntry | None = None
        self._loading_editor = False
        self._dirty_editor = False
        self._selected_calendar_date: str = ""
        self._sync_worker: SyncWorker | None = None
        self._sync_after_current = False

        self.setWindowTitle("Personal Diary")
        self.resize(1240, 780)
        self.setMinimumSize(940, 620)

        self._setup_ui()
        self._apply_theme(self.config.theme)
        self._setup_timers()
        self.storage.purge_expired_trash(self._dek)
        self._reload_entries(select_first=True)

        # Startup cloud sync
        if self.config.sync_enabled:
            QTimer.singleShot(300, self.trigger_sync)
        else:
            self._set_sync_status("Offline", "Saved locally. Click 'Sync now' anytime to connect GitHub backup.")

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(14, 14, 14, 14)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(8)
        outer.addWidget(self.splitter)

        self.splitter.addWidget(self._build_sidebar())
        self.splitter.addWidget(self._build_entry_list_panel())
        self.splitter.addWidget(self._build_editor_panel())

        for btn in self.findChildren(QPushButton):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.splitter.setSizes([290, 320, 630])

    def _build_sidebar(self) -> QFrame:
        card = QFrame()
        card.setObjectName("CardPanel")
        card.setMinimumWidth(260)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        title = QLabel("Personal Diary")
        title.setObjectName("HeaderTitle")
        layout.addWidget(title)

        # Live Clock & Today's Date
        self.clock_label = QLabel()
        self.clock_label.setObjectName("ClockLabel")
        self.today_label = QLabel()
        self.today_label.setObjectName("MutedLabel")
        self.today_label.setWordWrap(True)
        layout.addWidget(self.clock_label)
        layout.addWidget(self.today_label)

        # Calendar highlighting days with entries
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.clicked.connect(self._on_calendar_date_clicked)
        layout.addWidget(self.calendar)

        self.clear_date_btn = QPushButton("Show All Dates")
        self.clear_date_btn.clicked.connect(self._clear_calendar_filter)
        layout.addWidget(self.clear_date_btn)

        # Filters
        filter_title = QLabel("Filters")
        filter_title.setStyleSheet("font-weight: 700; margin-top: 4px;")
        layout.addWidget(filter_title)

        self.mood_filter = QComboBox()
        self.mood_filter.addItem("All Moods", "all")
        for m in MOOD_OPTIONS:
            self.mood_filter.addItem(m, m)
        self.mood_filter.currentIndexChanged.connect(self._apply_filters)
        layout.addWidget(self.mood_filter)

        self.tag_filter = QComboBox()
        self.tag_filter.addItem("All Tags", "all")
        self.tag_filter.currentIndexChanged.connect(self._apply_filters)
        layout.addWidget(self.tag_filter)

        # Date Range Filter
        range_row_from = QHBoxLayout()
        self.use_from_cb = QCheckBox("From")
        self.from_date = QDateEdit(QDate.currentDate().addMonths(-1))
        self.from_date.setCalendarPopup(True)
        self.from_date.setEnabled(False)
        self.use_from_cb.toggled.connect(lambda c: [self.from_date.setEnabled(c), self._apply_filters()])
        self.from_date.dateChanged.connect(self._apply_filters)
        range_row_from.addWidget(self.use_from_cb)
        range_row_from.addWidget(self.from_date, 1)
        layout.addLayout(range_row_from)

        range_row_to = QHBoxLayout()
        self.use_to_cb = QCheckBox("To    ")
        self.to_date = QDateEdit(QDate.currentDate())
        self.to_date.setCalendarPopup(True)
        self.to_date.setEnabled(False)
        self.use_to_cb.toggled.connect(lambda c: [self.to_date.setEnabled(c), self._apply_filters()])
        self.to_date.dateChanged.connect(self._apply_filters)
        range_row_to.addWidget(self.use_to_cb)
        range_row_to.addWidget(self.to_date, 1)
        layout.addLayout(range_row_to)

        layout.addStretch()

        self.trash_btn = QPushButton("Trash")
        self.trash_btn.setToolTip("View deleted entries (kept for 30 days)")
        self.trash_btn.clicked.connect(self._open_trash)
        layout.addWidget(self.trash_btn)

        # Bottom Navigation Actions
        nav_row = QHBoxLayout()
        self.theme_btn = QPushButton()
        self.theme_btn.setToolTip("Toggle Light / Dark Theme")
        self.theme_btn.clicked.connect(self._toggle_theme)

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.clicked.connect(self._open_settings)

        self.lock_btn = QPushButton("Lock")
        self.lock_btn.setToolTip("Lock Diary Now")
        self.lock_btn.clicked.connect(self.lock_now)

        nav_row.addWidget(self.theme_btn)
        nav_row.addWidget(self.settings_btn, 1)
        nav_row.addWidget(self.lock_btn)
        layout.addLayout(nav_row)
        return card

    def _build_entry_list_panel(self) -> QFrame:
        card = QFrame()
        card.setObjectName("CardPanel")
        card.setMinimumWidth(280)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.new_btn = QPushButton("New Entry")
        self.new_btn.setObjectName("PrimaryButton")
        self.new_btn.clicked.connect(self._create_new_entry)

        self.export_all_btn = QPushButton("Export PDF")
        self.export_all_btn.setToolTip("Export filtered entries to PDF")
        self.export_all_btn.clicked.connect(self._export_filtered_pdf)

        top_row.addWidget(self.new_btn, 1)
        top_row.addWidget(self.export_all_btn)
        layout.addLayout(top_row)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search title, thoughts, mood, or #tag...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._apply_filters)
        search_row.addWidget(self.search_input)
        layout.addLayout(search_row)

        self.list_count_label = QLabel("0 entries")
        self.list_count_label.setObjectName("MutedLabel")
        layout.addWidget(self.list_count_label)

        self.list_stack = QStackedWidget()
        self.entry_list = QListWidget()
        self.entry_list.setWordWrap(True)
        self.entry_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.entry_list.currentRowChanged.connect(self._on_entry_selected)

        self.empty_list_label = QLabel(
            "No entries yet.\n\nClick 'New Entry' to write your first encrypted thought."
        )
        self.empty_list_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_list_label.setWordWrap(True)
        self.empty_list_label.setObjectName("MutedLabel")

        self.list_stack.addWidget(self.entry_list)
        self.list_stack.addWidget(self.empty_list_label)
        layout.addWidget(self.list_stack, 1)
        return card

    def _build_editor_panel(self) -> QFrame:
        card = QFrame()
        card.setObjectName("CardPanel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # Top Sync & Save Status Bar
        status_card = QFrame()
        status_card.setObjectName("StatusBarCard")
        status_row = QHBoxLayout(status_card)
        status_row.setContentsMargins(10, 4, 10, 4)
        self.sync_dot = QLabel("●")
        self.sync_status_label = QLabel("Synced")
        self.sync_status_label.setStyleSheet("font-weight: 600;")

        self.sync_now_btn = QPushButton("Sync now")
        self.sync_now_btn.clicked.connect(lambda: self.trigger_sync(interactive=True))

        self.save_status_label = QLabel("Ready")
        self.save_status_label.setObjectName("MutedLabel")

        status_row.addWidget(self.sync_dot)
        status_row.addWidget(self.sync_status_label)
        status_row.addWidget(self.sync_now_btn)
        status_row.addStretch()
        status_row.addWidget(self.save_status_label)
        layout.addWidget(status_card)

        # Stacked Editor vs Friendly Empty State
        self.editor_stack = QStackedWidget()
        self._editor_opacity = QGraphicsOpacityEffect(self.editor_stack)
        self.editor_stack.setGraphicsEffect(self._editor_opacity)

        empty_editor = QLabel(
            "Select an entry from the list or click 'New Entry' to start writing.\n\n"
            "Everything is encrypted with AES-256-GCM on your device."
        )
        empty_editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_editor.setWordWrap(True)
        empty_editor.setObjectName("MutedLabel")

        editor_container = QWidget()
        ed_layout = QVBoxLayout(editor_container)
        ed_layout.setContentsMargins(0, 0, 0, 0)
        ed_layout.setSpacing(10)

        # Title
        self.title_input = QLineEdit()
        self.title_input.setObjectName("EntryTitleInput")
        self.title_input.setPlaceholderText("Entry title...")
        self.title_input.textChanged.connect(self._on_editor_changed)
        ed_layout.addWidget(self.title_input)

        # Date, Time, Mood, Tags Row
        meta_row = QHBoxLayout()
        self.entry_date_edit = QDateEdit()
        self.entry_date_edit.setCalendarPopup(True)
        self.entry_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.entry_date_edit.dateChanged.connect(self._on_editor_changed)

        self.entry_time_edit = QTimeEdit()
        self.entry_time_edit.setDisplayFormat("HH:mm")
        self.entry_time_edit.timeChanged.connect(self._on_editor_changed)

        self.mood_combo = QComboBox()
        self.mood_combo.addItems(MOOD_OPTIONS)
        self.mood_combo.currentIndexChanged.connect(self._on_editor_changed)

        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("Tags (comma separated, e.g. gratitude, work)")
        self.tags_input.textChanged.connect(self._on_editor_changed)

        meta_row.addWidget(QLabel("Date:"))
        meta_row.addWidget(self.entry_date_edit)
        meta_row.addWidget(QLabel("Time:"))
        meta_row.addWidget(self.entry_time_edit)
        meta_row.addWidget(QLabel("Mood:"))
        meta_row.addWidget(self.mood_combo, 1)
        ed_layout.addLayout(meta_row)

        tags_row = QHBoxLayout()
        tags_row.addWidget(QLabel("Tags:"))
        tags_row.addWidget(self.tags_input, 1)
        ed_layout.addLayout(tags_row)

        # Formatting & Entry Action Toolbar
        toolbar_bar = QFrame()
        toolbar_bar.setObjectName("ToolbarBar")
        fmt_row = QHBoxLayout(toolbar_bar)
        fmt_row.setContentsMargins(8, 6, 8, 6)
        fmt_row.setSpacing(6)
        self.bold_btn = QPushButton("")
        self.bold_btn.setToolTip("Bold (Ctrl+B)")
        self.bold_btn.setFixedWidth(36)
        self.bold_btn.setCheckable(True)
        self.bold_btn.setShortcut("Ctrl+B")
        self.bold_btn.clicked.connect(self._toggle_bold)

        self.italic_btn = QPushButton("")
        self.italic_btn.setToolTip("Italic (Ctrl+I)")
        self.italic_btn.setFixedWidth(36)
        self.italic_btn.setCheckable(True)
        self.italic_btn.setShortcut("Ctrl+I")
        self.italic_btn.clicked.connect(self._toggle_italic)

        self.underline_btn = QPushButton("")
        self.underline_btn.setToolTip("Underline (Ctrl+U)")
        self.underline_btn.setFixedWidth(36)
        self.underline_btn.setCheckable(True)
        self.underline_btn.setShortcut("Ctrl+U")
        self.underline_btn.clicked.connect(self._toggle_underline)

        self.bullet_btn = QPushButton("")
        self.bullet_btn.setToolTip("Bullet List")
        self.bullet_btn.setFixedWidth(36)
        self.bullet_btn.setCheckable(True)
        self.bullet_btn.clicked.connect(self._toggle_bullet_list)

        self.export_one_btn = QPushButton("PDF")
        self.export_one_btn.setToolTip("Export current entry to PDF")
        self.export_one_btn.clicked.connect(self._export_current_pdf)

        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.clicked.connect(self._delete_current_entry)

        fmt_row.addWidget(self.bold_btn)
        fmt_row.addWidget(self.italic_btn)
        fmt_row.addWidget(self.underline_btn)
        fmt_row.addWidget(self.bullet_btn)
        fmt_row.addStretch()
        fmt_row.addWidget(self.export_one_btn)
        fmt_row.addWidget(self.delete_btn)
        ed_layout.addWidget(toolbar_bar)

        # Rich Text Editor
        self.editor = QTextEdit()
        self.editor.setObjectName("DiaryEditor")
        self.editor.setPlaceholderText("Write freely... your thoughts are saved automatically.")
        self.editor.textChanged.connect(self._on_editor_changed)
        self.editor.cursorPositionChanged.connect(self._update_format_buttons)
        ed_layout.addWidget(self.editor, 1)

        # Timestamps & Word Count Footer
        footer_row = QHBoxLayout()
        self.timestamps_label = QLabel("")
        self.timestamps_label.setObjectName("MutedLabel")
        self.word_count_label = QLabel("0 words")
        self.word_count_label.setObjectName("MutedLabel")
        footer_row.addWidget(self.timestamps_label, 1)
        footer_row.addWidget(self.word_count_label)
        ed_layout.addLayout(footer_row)

        self.editor_stack.addWidget(empty_editor)
        self.editor_stack.addWidget(editor_container)
        layout.addWidget(self.editor_stack, 1)
        return card

    # ------------------------------------------------------------------
    # Timers & Auto-Lock
    # ------------------------------------------------------------------
    def _setup_timers(self) -> None:
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(1200)
        self._autosave_timer.timeout.connect(self._save_current_entry)

        self._inactivity_timer = QTimer(self)
        self._inactivity_timer.setSingleShot(True)
        self._inactivity_timer.timeout.connect(self.lock_now)
        self._reset_inactivity_timer()

        self._inactivity_filter = InactivityFilter(self)
        self._inactivity_filter.activity_detected.connect(self._reset_inactivity_timer)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._inactivity_filter)

    def _reset_inactivity_timer(self) -> None:
        if self._dek is not None:
            self._inactivity_timer.start(self.config.auto_lock_minutes * 60 * 1000)

    def _update_clock(self) -> None:
        now = datetime.now().astimezone()
        self.clock_label.setText(now.strftime("%H:%M:%S"))
        self.today_label.setText(now.strftime("%A, %B %d, %Y (%Z)"))

    # ------------------------------------------------------------------
    # Theme & Icons
    # ------------------------------------------------------------------
    def _apply_theme(self, theme: str) -> None:
        self.config.theme = theme
        self.setStyleSheet(build_stylesheet(theme))
        p = get_palette(theme)
        ic = p["icon"]

        self.new_btn.setIcon(make_icon("plus", "#FFFFFF"))
        self.export_all_btn.setIcon(make_icon("pdf", ic))
        self.export_one_btn.setIcon(make_icon("pdf", ic))
        self.delete_btn.setIcon(make_icon("trash", p["danger"]))
        self.trash_btn.setIcon(make_icon("trash", ic))
        self.sync_now_btn.setIcon(make_icon("sync", ic))
        self.settings_btn.setIcon(make_icon("settings", ic))
        self.lock_btn.setIcon(make_icon("lock", ic))
        self.theme_btn.setIcon(make_icon("sun" if theme == "dark" else "moon", ic))
        self.bold_btn.setIcon(make_icon("bold", ic))
        self.italic_btn.setIcon(make_icon("italic", ic))
        self.underline_btn.setIcon(make_icon("underline", ic))
        self.bullet_btn.setIcon(make_icon("list", ic))
        self._highlight_calendar_dates()

    def _toggle_theme(self) -> None:
        new_theme = "light" if self.config.theme == "dark" else "dark"
        self._apply_theme(new_theme)
        self.storage.save_config(self.config)

    # ------------------------------------------------------------------
    # Entry Loading, Filtering & Calendar Highlighting
    # ------------------------------------------------------------------
    def _reload_entries(self, select_first: bool = False, select_id: str | None = None) -> None:
        if self._dek is None:
            return
        self._entries = self.storage.load_all_entries(self._dek)
        self._refresh_tag_filter()
        self._highlight_calendar_dates()
        self._refresh_trash_button()
        self._apply_filters(select_id=select_id)
        if select_first and self._filtered_entries and not select_id:
            self.entry_list.setCurrentRow(0)

    def _refresh_trash_button(self) -> None:
        if self._dek is None:
            return
        count = len(self.storage.load_trashed_entries(self._dek))
        self.trash_btn.setText(f"Trash ({count})" if count > 0 else "Trash")

    def _refresh_tag_filter(self) -> None:
        current_tag = self.tag_filter.currentData() or "all"
        all_tags = sorted({tag for e in self._entries for tag in e.tags})
        self.tag_filter.blockSignals(True)
        self.tag_filter.clear()
        self.tag_filter.addItem("All Tags", "all")
        for tag in all_tags:
            self.tag_filter.addItem(f"#{tag}", tag)
        idx = self.tag_filter.findData(current_tag)
        self.tag_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.tag_filter.blockSignals(False)

    def _highlight_calendar_dates(self) -> None:
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        p = get_palette(self.config.theme)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(p["accent"]))
        fmt.setForeground(QColor("#FFFFFF"))
        fmt.setFontWeight(QFont.Weight.Bold)

        for entry in self._entries:
            qd = QDate.fromString(entry.entry_date, "yyyy-MM-dd")
            if qd.isValid():
                self.calendar.setDateTextFormat(qd, fmt)

    def _on_calendar_date_clicked(self, qdate: QDate) -> None:
        self._selected_calendar_date = qdate.toString("yyyy-MM-dd")
        self.clear_date_btn.setText(f"Date: {self._selected_calendar_date} (Clear)")
        self._apply_filters()

    def _clear_calendar_filter(self) -> None:
        self._selected_calendar_date = ""
        self.clear_date_btn.setText("Show All Dates")
        self._apply_filters()

    @staticmethod
    def _format_entry_list_text(entry: DiaryEntry) -> str:
        title = entry.title.strip() or "Untitled"
        try:
            dt = datetime.strptime(entry.entry_date, "%Y-%m-%d")
            date_pretty = dt.strftime("%b %d, %Y").replace(" 0", " ")
        except ValueError:
            date_pretty = entry.entry_date
        preview = format_entry_preview(entry.content_html, entry.content_text, max_chars=80)
        tags_str = " ".join(f"#{t}" for t in entry.tags[:3])
        meta = f"{date_pretty} · {entry.entry_time} · {entry.mood}"
        if tags_str:
            meta += f" · {tags_str}"
        return f"{title}\n{meta}\n{preview}"

    def _apply_filters(self, *_args: object, select_id: str | None = None) -> None:
        date_from = self.from_date.date().toString("yyyy-MM-dd") if self.use_from_cb.isChecked() else ""
        date_to = self.to_date.date().toString("yyyy-MM-dd") if self.use_to_cb.isChecked() else ""
        mood = str(self.mood_filter.currentData() or "all")
        tag = str(self.tag_filter.currentData() or "all")
        kw = self.search_input.text()

        self._filtered_entries = DiaryStorage.filter_entries(
            self._entries,
            keyword=kw,
            date_from=date_from,
            date_to=date_to,
            mood=mood,
            tag=tag,
            selected_date=self._selected_calendar_date,
        )

        self.entry_list.blockSignals(True)
        self.entry_list.clear()
        for entry in self._filtered_entries:
            item = QListWidgetItem(self._format_entry_list_text(entry))
            item.setData(Qt.ItemDataRole.UserRole, entry.entry_id)
            self.entry_list.addItem(item)
        self.entry_list.blockSignals(False)

        count = len(self._filtered_entries)
        self.list_count_label.setText(f"{count} {'entry' if count == 1 else 'entries'}")

        if count == 0:
            if not self._entries:
                self.empty_list_label.setText(
                    "No entries yet.\n\nClick 'New Entry' to write your first encrypted thought."
                )
            else:
                self.empty_list_label.setText(
                    "No entries match your search or filters.\n\nTry clearing a filter."
                )
            self.list_stack.setCurrentIndex(1)
            self._current_entry = None
            self.editor_stack.setCurrentIndex(0)
        else:
            self.list_stack.setCurrentIndex(0)
            target_id = select_id or (self._current_entry.entry_id if self._current_entry else None)
            row_to_select = 0
            if target_id:
                for idx, e in enumerate(self._filtered_entries):
                    if e.entry_id == target_id:
                        row_to_select = idx
                        break
            self.entry_list.setCurrentRow(row_to_select)

    # ------------------------------------------------------------------
    # Editor Operations & Auto-Save
    # ------------------------------------------------------------------
    def _animate_editor_fade(self) -> None:
        anim = QPropertyAnimation(self._editor_opacity, b"opacity", self)
        anim.setDuration(180)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()

    def _on_entry_selected(self, row: int) -> None:
        if self._dirty_editor:
            self._save_current_entry()

        if row < 0 or row >= len(self._filtered_entries):
            self._current_entry = None
            self.editor_stack.setCurrentIndex(0)
            return

        entry = self._filtered_entries[row]
        self._load_entry_into_editor(entry)

    def _load_entry_into_editor(self, entry: DiaryEntry) -> None:
        self._loading_editor = True
        self._dirty_editor = False
        self._current_entry = entry

        self.title_input.setText(entry.title)
        qd = QDate.fromString(entry.entry_date, "yyyy-MM-dd")
        self.entry_date_edit.setDate(qd if qd.isValid() else QDate.currentDate())
        qt = QTime.fromString(entry.entry_time, "HH:mm")
        self.entry_time_edit.setTime(qt if qt.isValid() else QTime.currentTime())

        mood_idx = self.mood_combo.findText(entry.mood)
        self.mood_combo.setCurrentIndex(mood_idx if mood_idx >= 0 else 0)
        self.tags_input.setText(", ".join(entry.tags))
        self.editor.setHtml(entry.content_html)

        self.timestamps_label.setText(
            f"Created: {entry.created_at}   |   Last Modified: {entry.updated_at}"
        )
        self.save_status_label.setText("Saved")
        self.editor_stack.setCurrentIndex(1)
        self._update_word_count()
        self._loading_editor = False
        self._animate_editor_fade()

    def _update_word_count(self) -> None:
        text = self.editor.toPlainText().strip()
        words = len(text.split()) if text else 0
        chars = len(text)
        self.word_count_label.setText(f"{words} word{'s' if words != 1 else ''} · {chars} chars")

    def _create_new_entry(self) -> None:
        if self._dek is None:
            return
        if self._dirty_editor:
            self._save_current_entry()

        entry = DiaryEntry()
        if self._selected_calendar_date:
            entry.entry_date = self._selected_calendar_date
        self.storage.save_entry(self._dek, entry, mark_dirty=True)
        self._reload_entries(select_id=entry.entry_id)
        self.title_input.setFocus()
        if self.config.sync_enabled:
            self.trigger_sync()

    def _on_editor_changed(self) -> None:
        if self._loading_editor or self._current_entry is None:
            return
        self._dirty_editor = True
        self._update_word_count()
        self.save_status_label.setText("Typing...")
        self._autosave_timer.start()

    def _save_current_entry(self) -> None:
        if self._dek is None or self._current_entry is None or not self._dirty_editor:
            return
        self._autosave_timer.stop()

        entry = self._current_entry
        entry.title = self.title_input.text().strip()
        entry.entry_date = self.entry_date_edit.date().toString("yyyy-MM-dd")
        entry.entry_time = self.entry_time_edit.time().toString("HH:mm")
        entry.mood = self.mood_combo.currentText()
        entry.tags = normalize_tags(self.tags_input.text())
        entry.content_html = self.editor.toHtml()
        entry.content_text = html_to_plain_text(entry.content_html)
        entry.touch_modified()

        self.storage.save_entry(self._dek, entry, mark_dirty=True)
        self._dirty_editor = False
        self.save_status_label.setText(f"Auto-saved at {datetime.now().strftime('%H:%M:%S')}")
        self.timestamps_label.setText(
            f"Created: {entry.created_at}   |   Last Modified: {entry.updated_at}"
        )

        # Refresh sidebar/list metadata without resetting editor cursor
        self._entries = self.storage.load_all_entries(self._dek)
        self._refresh_tag_filter()
        self._highlight_calendar_dates()
        self._update_list_item_text(entry)

        if self.config.sync_enabled:
            self.trigger_sync()

    def _update_list_item_text(self, entry: DiaryEntry) -> None:
        for row in range(self.entry_list.count()):
            item = self.entry_list.item(row)
            if item and item.data(Qt.ItemDataRole.UserRole) == entry.entry_id:
                item.setText(self._format_entry_list_text(entry))
                break

    def _delete_current_entry(self) -> None:
        if self._current_entry is None or self._dek is None:
            return
        title = self._current_entry.title.strip() or "Untitled Entry"
        reply = QMessageBox.question(
            self,
            "Move to Trash",
            f"Move '{title}' to Trash?\n\n"
            f"It will remain in encrypted Trash for {TRASH_RETENTION_DAYS} days before permanent deletion.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._autosave_timer.stop()
        self._dirty_editor = False
        deleted_id = self._current_entry.entry_id
        self._current_entry = None
        self.storage.trash_entry(self._dek, deleted_id)
        self._reload_entries(select_first=True)
        if self.config.sync_enabled:
            self.trigger_sync()

    # ------------------------------------------------------------------
    # Rich Text Formatting
    # ------------------------------------------------------------------
    def _toggle_bold(self, checked: bool) -> None:
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Weight.Bold if checked else QFont.Weight.Normal)
        self.editor.mergeCurrentCharFormat(fmt)
        self.editor.setFocus()

    def _toggle_italic(self, checked: bool) -> None:
        fmt = QTextCharFormat()
        fmt.setFontItalic(checked)
        self.editor.mergeCurrentCharFormat(fmt)
        self.editor.setFocus()

    def _toggle_underline(self, checked: bool) -> None:
        fmt = QTextCharFormat()
        fmt.setFontUnderline(checked)
        self.editor.mergeCurrentCharFormat(fmt)
        self.editor.setFocus()

    def _toggle_bullet_list(self) -> None:
        cursor = self.editor.textCursor()
        current_list = cursor.currentList()
        if current_list is None:
            list_fmt = QTextListFormat()
            list_fmt.setStyle(QTextListFormat.Style.ListDisc)
            cursor.createList(list_fmt)
        else:
            block_fmt = cursor.blockFormat()
            block_fmt.setObjectIndex(-1)
            cursor.setBlockFormat(block_fmt)
        self.editor.setFocus()

    def _update_format_buttons(self) -> None:
        fmt = self.editor.currentCharFormat()
        self.bold_btn.setChecked(fmt.fontWeight() >= QFont.Weight.Bold)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.underline_btn.setChecked(fmt.fontUnderline())
        self.bullet_btn.setChecked(self.editor.textCursor().currentList() is not None)

    # ------------------------------------------------------------------
    # PDF Export
    # ------------------------------------------------------------------
    def _export_current_pdf(self) -> None:
        if self._current_entry is None:
            return
        if self._dirty_editor:
            self._save_current_entry()
        self._export_entries_dialog([self._current_entry], f"diary_{self._current_entry.entry_date}.pdf")

    def _export_filtered_pdf(self) -> None:
        if self._dirty_editor:
            self._save_current_entry()
        if not self._filtered_entries:
            QMessageBox.information(self, "Nothing to Export", "There are no entries in the current view.")
            return
        self._export_entries_dialog(self._filtered_entries, "personal_diary_export.pdf")

    def _export_entries_dialog(self, entries: list[DiaryEntry], default_name: str) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Diary to PDF",
            str(Path.home() / "Documents" / default_name),
            "PDF Files (*.pdf)",
        )
        if not path:
            return
        try:
            export_entries_to_pdf(entries, path)
            QMessageBox.information(self, "Export Complete", f"Exported {len(entries)} entry(s) to:\n{path}")
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", f"Could not export PDF:\n{exc}")

    # ------------------------------------------------------------------
    # GitHub Sync
    # ------------------------------------------------------------------
    def _set_sync_status(self, status: str, tooltip: str = "") -> None:
        p = get_palette(self.config.theme)
        color_map = {
            "Synced": p["success"],
            "Syncing": p["accent"],
            "Offline": p["warning"],
            "Error": p["danger"],
        }
        color = color_map.get(status, p["muted"])
        self.sync_dot.setStyleSheet(f"color: {color}; font-size: 16px;")
        self.sync_status_label.setText(status)
        self.sync_status_label.setToolTip(tooltip)

    def trigger_sync(self, interactive: bool = False) -> None:
        if self._dek is None:
            return
        if self._dirty_editor:
            self._save_current_entry()
            return
        if not self.config.sync_enabled:
            self._set_sync_status("Offline", "Saved locally. Click 'Sync now' anytime to connect GitHub backup.")
            if interactive:
                self._open_settings()
            return

        token = self.token_store.get_token()
        if not self.config.github_username or not self.config.github_repo or not token:
            self._set_sync_status("Error", "GitHub username, repo, or token is missing in Settings.")
            if interactive:
                self._open_settings()
            return

        if self._sync_worker is not None and self._sync_worker.isRunning():
            self._sync_after_current = True
            return

        self._set_sync_status("Syncing", "Syncing encrypted entries with private GitHub repository...")
        self.sync_now_btn.setEnabled(False)

        self._sync_worker = SyncWorker(
            self.storage,
            self._dek,
            self.config.github_username,
            self.config.github_repo,
            token,
        )
        self._sync_worker.finished_ok.connect(self._on_sync_finished)
        self._sync_worker.failed.connect(self._on_sync_failed)
        self._sync_worker.start()

    def _on_sync_finished(self, result: SyncResult) -> None:
        self.sync_now_btn.setEnabled(True)
        self.config.last_sync_at = result.synced_at
        self.storage.save_config(self.config)
        summary = (
            f"Last synced: {result.synced_at} | "
            f"Uploaded: {result.uploaded}, Downloaded: {result.downloaded}, "
            f"Conflicts kept: {result.conflicts_preserved}"
        )
        self._set_sync_status("Synced", summary)

        if result.downloaded or result.deleted_local or result.conflicts_preserved:
            if self._dek is not None:
                self.storage.purge_expired_trash(self._dek)
            current_id = self._current_entry.entry_id if self._current_entry else None
            self._reload_entries(select_id=current_id)

        if self._sync_after_current:
            self._sync_after_current = False
            self.trigger_sync()

    def _on_sync_failed(self, status: str, detail: str) -> None:
        self.sync_now_btn.setEnabled(True)
        self._set_sync_status(status, detail)
        if status == "Error":
            self.save_status_label.setText(detail)

    # ------------------------------------------------------------------
    # Settings, Lock & Close
    # ------------------------------------------------------------------
    def _open_trash(self) -> None:
        if self._dek is None:
            return
        if self._dirty_editor:
            self._save_current_entry()

        dlg = TrashDialog(self.storage, self._dek, theme=self.config.theme, parent=self)
        dlg.exec()
        if dlg.changed:
            current_id = self._current_entry.entry_id if self._current_entry else None
            self._reload_entries(select_id=current_id)
            if self.config.sync_enabled:
                self.trigger_sync()

    def _open_settings(self) -> None:
        if self._dek is None:
            return
        if self._dirty_editor:
            self._save_current_entry()

        dlg = SettingsDialog(self.storage, self.token_store, self.config, self._dek, self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.config = self.storage.load_config()
            self._apply_theme(self.config.theme)
            self._reset_inactivity_timer()
            if dlg.restored_entries:
                self._reload_entries(select_first=True)
            if self.config.sync_enabled:
                self.trigger_sync()
            else:
                self._set_sync_status("Offline", "GitHub sync disabled.")
        elif dlg.restored_entries:
            self._reload_entries(select_first=True)

    def lock_now(self) -> None:
        """Flush changes, clear in-memory encryption key, and lock the app."""
        if self._dirty_editor:
            self._save_current_entry()
        self._inactivity_timer.stop()
        self._dek = None
        self._entries.clear()
        self._filtered_entries.clear()
        self._current_entry = None
        self.editor.clear()
        self.title_input.clear()
        self.entry_list.clear()
        self.hide()
        if self._on_lock_callback:
            self._on_lock_callback()
        else:
            self.lock_requested.emit()

    def resume_with_dek(self, dek: bytes) -> None:
        """Restore window after unlocking."""
        self._dek = dek
        self._reload_entries(select_first=True)
        self._reset_inactivity_timer()
        self.show()
        self.raise_()
        self.activateWindow()
        if self.config.sync_enabled:
            self.trigger_sync()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._dirty_editor:
            self._save_current_entry()
        if self._sync_worker is not None and self._sync_worker.isRunning():
            self._sync_worker.wait(3000)
        self._dek = None
        super().closeEvent(event)
