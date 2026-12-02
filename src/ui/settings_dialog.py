"""Settings dialog for themes, auto-lock timeout, password change, and GitHub sync."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.crypto import CryptoError
from src.github_sync import GitHubSyncClient, SyncError
from src.models import AppConfig
from src.storage import DiaryStorage, TokenStore
from src.ui.setup_dialog import GITHUB_GUIDE_HTML


class SettingsDialog(QDialog):
    """Application settings and GitHub cloud backup configuration."""

    def __init__(
        self,
        storage: DiaryStorage,
        token_store: TokenStore,
        config: AppConfig,
        dek: bytes,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.storage = storage
        self.token_store = token_store
        self.config = config
        self.dek = dek
        self.restored_entries = False

        self.setWindowTitle("Settings")
        self.setMinimumSize(620, 620)
        self.resize(650, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        # Appearance & Security Card
        sec_card = QFrame()
        sec_card.setObjectName("CardPanel")
        sec_form = QFormLayout(sec_card)
        sec_form.setContentsMargins(16, 16, 16, 16)
        sec_form.setSpacing(10)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.setCurrentText(self.config.theme)

        self.lock_spin = QSpinBox()
        self.lock_spin.setRange(1, 120)
        self.lock_spin.setValue(self.config.auto_lock_minutes)
        self.lock_spin.setSuffix(" min")

        self.new_pw_input = QLineEdit()
        self.new_pw_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_pw_input.setPlaceholderText("Leave blank to keep current password")

        sec_form.addRow("Theme:", self.theme_combo)
        sec_form.addRow("Auto-lock after inactivity:", self.lock_spin)
        sec_form.addRow("New Master Password:", self.new_pw_input)
        root.addWidget(sec_card)

        # GitHub Cloud Backup Card
        gh_card = QFrame()
        gh_card.setObjectName("CardPanel")
        gh_layout = QVBoxLayout(gh_card)
        gh_layout.setContentsMargins(16, 16, 16, 16)
        gh_layout.setSpacing(8)

        self.sync_cb = QCheckBox("Enable Private GitHub Cloud Backup")
        self.sync_cb.setChecked(self.config.sync_enabled)
        gh_layout.addWidget(self.sync_cb)

        gh_form = QFormLayout()
        self.user_input = QLineEdit(self.config.github_username)
        self.repo_input = QLineEdit(self.config.github_repo)
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        existing_token = self.token_store.get_token()
        if existing_token:
            self.token_input.setPlaceholderText("Token saved in Windows Credential Manager (enter to replace)")
        else:
            self.token_input.setPlaceholderText("Fine-grained PAT (Contents: Read and write)")

        gh_form.addRow("GitHub Username:", self.user_input)
        gh_form.addRow("Private Repo Name:", self.repo_input)
        gh_form.addRow("Fine-Grained Token:", self.token_input)
        gh_layout.addLayout(gh_form)

        gh_actions = QHBoxLayout()
        test_btn = QPushButton("Verify Private Repo")
        test_btn.clicked.connect(self._test_connection)
        restore_btn = QPushButton("Restore All From GitHub")
        restore_btn.clicked.connect(self._restore_from_github)
        gh_actions.addWidget(test_btn)
        gh_actions.addWidget(restore_btn)
        gh_actions.addStretch()
        gh_layout.addLayout(gh_actions)

        guide = QTextBrowser()
        guide.setHtml(GITHUB_GUIDE_HTML)
        guide.setMaximumHeight(175)
        gh_layout.addWidget(guide)

        root.addWidget(gh_card, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._save)
        footer.addWidget(cancel_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

    def _effective_token(self) -> str:
        typed = self.token_input.text().strip()
        return typed if typed else self.token_store.get_token()

    def _test_connection(self) -> None:
        user = self.user_input.text().strip()
        repo = self.repo_input.text().strip()
        token = self._effective_token()
        try:
            client = GitHubSyncClient(user, repo, token)
            client.verify_private_repo()
            QMessageBox.information(
                self,
                "Verified",
                f"Connected to private repository '{user}/{repo}' successfully!",
            )
        except SyncError as exc:
            QMessageBox.critical(self, "Verification Failed", str(exc))

    def _restore_from_github(self) -> None:
        user = self.user_input.text().strip()
        repo = self.repo_input.text().strip()
        token = self._effective_token()
        try:
            client = GitHubSyncClient(user, repo, token)
            result = client.sync(self.storage, self.dek)
            self.restored_entries = True
            QMessageBox.information(
                self,
                "Restore Complete",
                f"Downloaded {result.downloaded} entries and preserved {result.conflicts_preserved} conflicts.",
            )
        except (SyncError, CryptoError) as exc:
            QMessageBox.critical(self, "Restore Failed", str(exc))

    def _save(self) -> None:
        new_pw = self.new_pw_input.text()
        if new_pw:
            if len(new_pw) < 6:
                QMessageBox.warning(self, "Weak Password", "Master password must be at least 6 characters.")
                return
            try:
                self.storage.change_master_password(self.dek, new_pw)
            except CryptoError as exc:
                QMessageBox.critical(self, "Password Error", str(exc))
                return

        sync_enabled = self.sync_cb.isChecked()
        user = self.user_input.text().strip()
        repo = self.repo_input.text().strip()
        typed_token = self.token_input.text().strip()

        if sync_enabled:
            effective = typed_token or self.token_store.get_token()
            if not user or not repo or not effective:
                QMessageBox.warning(
                    self,
                    "Missing GitHub Details",
                    "Provide username, private repo name, and token to enable GitHub sync.",
                )
                return

        if typed_token:
            self.token_store.save_token(typed_token)

        self.config.theme = self.theme_combo.currentText()
        self.config.auto_lock_minutes = self.lock_spin.value()
        self.config.sync_enabled = sync_enabled
        self.config.github_username = user
        self.config.github_repo = repo
        self.storage.save_config(self.config)
        self.accept()
