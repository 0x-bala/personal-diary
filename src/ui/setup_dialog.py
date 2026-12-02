"""First-run setup wizard: create a new encrypted vault or restore from GitHub."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.crypto import CryptoError, unlock_with_password, unlock_with_recovery_key
from src.github_sync import GitHubSyncClient, SyncError
from src.models import AppConfig
from src.storage import DiaryStorage, TokenStore


GITHUB_GUIDE_HTML = """
<h3 style="margin-top:0;">How to Create Your Private GitHub Repo &amp; Fine-Grained Token</h3>
<ol style="padding-left: 18px; line-height: 1.5;">
  <li><b>Create a Private Repository:</b> Sign in to GitHub, click <b>+ &rarr; New repository</b>,
      name it (e.g. <code>my-diary-vault</code>), choose <b>Private</b> (required &mdash; public repos are refused),
      and click <b>Create repository</b>.</li>
  <li><b>Create a Fine-Grained Token:</b> Go to GitHub <b>Settings &rarr; Developer settings &rarr;
      Personal access tokens &rarr; Fine-grained tokens &rarr; Generate new token</b>.</li>
  <li><b>Scope to Only That Repo:</b> Under <i>Repository access</i>, select <b>Only select repositories</b>
      and pick your new private diary repository.</li>
  <li><b>Set Minimal Permission:</b> Under <i>Repository permissions &rarr; Contents</i>, select
      <b>Read and write</b>. Leave everything else at No access.</li>
  <li><b>Save Token:</b> Click <b>Generate token</b>, copy it, and paste it below. It is saved
      exclusively in <b>Windows Credential Manager</b> &mdash; never in source code, plain files, or logs.</li>
</ol>
"""


class SetupDialog(QDialog):
    """First-run setup dialog supporting new vault creation and new-PC GitHub restore."""

    def __init__(self, storage: DiaryStorage, token_store: TokenStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.storage = storage
        self.token_store = token_store
        self.dek: bytes | None = None
        self.config: AppConfig = storage.load_config()

        self.setWindowTitle("Personal Diary — First-Run Setup")
        self.setMinimumSize(640, 620)
        self.resize(680, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        header = QLabel("Welcome to Personal Diary")
        header.setObjectName("HeaderTitle")
        sub = QLabel(
            "Your thoughts are encrypted locally with AES-256-GCM before saving or syncing."
        )
        sub.setObjectName("MutedLabel")
        sub.setWordWrap(True)

        root.addWidget(header)
        root.addWidget(sub)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_create_tab(), "Create New Diary")
        self.tabs.addTab(self._build_restore_tab(), "Restore From GitHub")
        root.addWidget(self.tabs, 1)

    def _build_create_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        pw_card = QFrame()
        pw_card.setObjectName("CardPanel")
        pw_form = QFormLayout(pw_card)
        pw_form.setContentsMargins(16, 16, 16, 16)
        pw_form.setSpacing(10)

        self.pw_input = QLineEdit()
        self.pw_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_input.setPlaceholderText("Minimum 6 characters")

        self.pw_confirm = QLineEdit()
        self.pw_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_confirm.setPlaceholderText("Re-enter master password")

        pw_form.addRow("Master Password:", self.pw_input)
        pw_form.addRow("Confirm Password:", self.pw_confirm)
        layout.addWidget(pw_card)

        gh_card = QFrame()
        gh_card.setObjectName("CardPanel")
        gh_layout = QVBoxLayout(gh_card)
        gh_layout.setContentsMargins(16, 14, 16, 14)
        gh_layout.setSpacing(8)

        self.enable_sync_cb = QCheckBox(
            "Connect GitHub Cloud Backup now (optional — can add later when uploading)"
        )
        self.enable_sync_cb.setChecked(False)
        gh_layout.addWidget(self.enable_sync_cb)

        gh_form = QFormLayout()
        self.gh_user_input = QLineEdit()
        self.gh_user_input.setPlaceholderText("e.g. your-username")
        self.gh_user_input.setEnabled(False)
        self.gh_repo_input = QLineEdit()
        self.gh_repo_input.setPlaceholderText("e.g. my-diary-vault (must be Private)")
        self.gh_repo_input.setEnabled(False)
        self.gh_token_input = QLineEdit()
        self.gh_token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gh_token_input.setPlaceholderText("Fine-grained PAT (stored in Windows Credential Manager)")
        self.gh_token_input.setEnabled(False)

        gh_form.addRow("GitHub Username:", self.gh_user_input)
        gh_form.addRow("Private Repo Name:", self.gh_repo_input)
        gh_form.addRow("Fine-Grained Token:", self.gh_token_input)
        gh_layout.addLayout(gh_form)

        guide = QTextBrowser()
        guide.setHtml(GITHUB_GUIDE_HTML)
        guide.setMaximumHeight(180)
        gh_layout.addWidget(guide)

        self.enable_sync_cb.toggled.connect(
            lambda checked: [
                self.gh_user_input.setEnabled(checked),
                self.gh_repo_input.setEnabled(checked),
                self.gh_token_input.setEnabled(checked),
            ]
        )

        layout.addWidget(gh_card, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        create_btn = QPushButton("Create Encrypted Diary")
        create_btn.setObjectName("PrimaryButton")
        create_btn.clicked.connect(self._on_create)
        btn_row.addWidget(create_btn)
        layout.addLayout(btn_row)
        return tab

    def _build_restore_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        info = QLabel(
            "Restore your encrypted vault and all diary entries from your private GitHub repository."
        )
        info.setWordWrap(True)
        info.setObjectName("MutedLabel")
        layout.addWidget(info)

        card = QFrame()
        card.setObjectName("CardPanel")
        form = QFormLayout(card)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.r_user = QLineEdit()
        self.r_user.setPlaceholderText("GitHub username")
        self.r_repo = QLineEdit()
        self.r_repo.setPlaceholderText("Private repository name")
        self.r_token = QLineEdit()
        self.r_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.r_token.setPlaceholderText("Fine-grained PAT (Contents: Read & Write)")
        self.r_secret = QLineEdit()
        self.r_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.r_secret.setPlaceholderText("Master Password OR 24-char Recovery Key")

        form.addRow("GitHub Username:", self.r_user)
        form.addRow("Private Repo Name:", self.r_repo)
        form.addRow("Fine-Grained Token:", self.r_token)
        form.addRow("Password / Recovery Key:", self.r_secret)
        layout.addWidget(card)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        restore_btn = QPushButton("Restore All Entries From GitHub")
        restore_btn.setObjectName("PrimaryButton")
        restore_btn.clicked.connect(self._on_restore)
        btn_row.addWidget(restore_btn)
        layout.addLayout(btn_row)
        return tab

    def _on_create(self) -> None:
        pw = self.pw_input.text()
        confirm = self.pw_confirm.text()
        if len(pw) < 6:
            QMessageBox.warning(self, "Weak Password", "Master password must be at least 6 characters.")
            return
        if pw != confirm:
            QMessageBox.warning(self, "Mismatch", "Passwords do not match.")
            return

        sync_enabled = self.enable_sync_cb.isChecked()
        gh_user = self.gh_user_input.text().strip()
        gh_repo = self.gh_repo_input.text().strip()
        gh_token = self.gh_token_input.text().strip()

        if sync_enabled:
            if not gh_user or not gh_repo or not gh_token:
                QMessageBox.warning(
                    self,
                    "Missing GitHub Details",
                    "Please fill in GitHub username, private repo name, and token — or uncheck cloud backup to start offline.",
                )
                return
            try:
                client = GitHubSyncClient(gh_user, gh_repo, gh_token)
                client.verify_private_repo()
            except SyncError as exc:
                QMessageBox.critical(self, "GitHub Check Failed", str(exc))
                return

        try:
            dek, recovery_key = self.storage.initialize_vault(pw)
        except CryptoError as exc:
            QMessageBox.critical(self, "Setup Error", str(exc))
            return

        self.config.github_username = gh_user if sync_enabled else ""
        self.config.github_repo = gh_repo if sync_enabled else ""
        self.config.sync_enabled = sync_enabled
        self.storage.save_config(self.config)
        if sync_enabled:
            self.token_store.save_token(gh_token)

        self._show_recovery_key_dialog(recovery_key)
        self.dek = dek
        self.accept()

    def _show_recovery_key_dialog(self, recovery_key: str) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Save Your Recovery Key")
        dlg.setMinimumWidth(500)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(12)

        title = QLabel("Important: Save Your Recovery Key")
        title.setObjectName("HeaderTitle")
        v.addWidget(title)

        warn = QLabel(
            "WARNING: Store this recovery key in a safe place (e.g., password manager or printed paper).\n"
            "If you lose BOTH your master password and this recovery key, your encrypted diary entries "
            "CANNOT be recovered by anyone."
        )
        warn.setWordWrap(True)
        v.addWidget(warn)

        key_box = QLineEdit(recovery_key)
        key_box.setReadOnly(True)
        key_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        key_box.setStyleSheet("font-family: Consolas; font-size: 16px; font-weight: bold; padding: 10px;")
        v.addWidget(key_box)

        row = QHBoxLayout()
        copy_btn = QPushButton("Copy Recovery Key")
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(recovery_key))
        ok_btn = QPushButton("I Saved It Safely")
        ok_btn.setObjectName("PrimaryButton")
        ok_btn.clicked.connect(dlg.accept)
        row.addWidget(copy_btn)
        row.addStretch()
        row.addWidget(ok_btn)
        v.addLayout(row)

        dlg.exec()

    def _on_restore(self) -> None:
        user = self.r_user.text().strip()
        repo = self.r_repo.text().strip()
        token = self.r_token.text().strip()
        secret = self.r_secret.text().strip()

        if not user or not repo or not token or not secret:
            QMessageBox.warning(self, "Missing Fields", "Please fill in all restore fields.")
            return

        try:
            client = GitHubSyncClient(user, repo, token)
            header = client.download_vault_header()
            if header is None:
                QMessageBox.warning(
                    self,
                    "No Vault Found",
                    "No 'vault.json' was found in that repository. Is it the right diary repo?",
                )
                return

            try:
                dek = unlock_with_password(header, secret)
            except CryptoError:
                dek = unlock_with_recovery_key(header, secret)

            self.storage.save_vault_header(header)
            self.config.github_username = user
            self.config.github_repo = repo
            self.config.sync_enabled = True
            self.storage.save_config(self.config)
            self.token_store.save_token(token)

            result = client.sync(self.storage, dek)
            self.dek = dek
            QMessageBox.information(
                self,
                "Restore Complete",
                f"Successfully restored {result.downloaded} encrypted entries from GitHub.",
            )
            self.accept()
        except (SyncError, CryptoError) as exc:
            QMessageBox.critical(self, "Restore Failed", str(exc))
