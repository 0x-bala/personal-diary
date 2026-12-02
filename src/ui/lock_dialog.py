"""Lock screen dialog supporting Master Password and Recovery Key unlock."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.crypto import CryptoError
from src.storage import DiaryStorage


class LockDialog(QDialog):
    """Modal unlock screen for Master Password or Recovery Key."""

    def __init__(self, storage: DiaryStorage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.storage = storage
        self.dek: bytes | None = None

        self.setWindowTitle("Personal Diary — Locked")
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        title = QLabel("Diary Locked")
        title.setObjectName("HeaderTitle")
        subtitle = QLabel("Enter your master password to decrypt your entries.")
        subtitle.setObjectName("MutedLabel")
        subtitle.setWordWrap(True)

        layout.addWidget(title)
        layout.addWidget(subtitle)

        card = QFrame()
        card.setObjectName("CardPanel")
        form = QFormLayout(card)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.secret_input = QLineEdit()
        self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret_input.setPlaceholderText("Master password")
        self.secret_input.returnPressed.connect(self._on_unlock)

        self.recovery_cb = QCheckBox("Unlock using my 24-character Recovery Key")
        self.recovery_cb.toggled.connect(self._toggle_mode)

        form.addRow("Password:", self.secret_input)
        form.addRow("", self.recovery_cb)
        layout.addWidget(card)

        warn = QLabel(
            "Reminder: Losing both your master password and recovery key means entries cannot be recovered."
        )
        warn.setObjectName("MutedLabel")
        warn.setWordWrap(True)
        layout.addWidget(warn)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        unlock_btn = QPushButton("Unlock")
        unlock_btn.setObjectName("PrimaryButton")
        unlock_btn.clicked.connect(self._on_unlock)
        btn_row.addWidget(unlock_btn)
        layout.addLayout(btn_row)

    def _toggle_mode(self, use_recovery: bool) -> None:
        if use_recovery:
            self.secret_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.secret_input.setPlaceholderText("XXXX-XXXX-XXXX-XXXX-XXXX-XXXX")
        else:
            self.secret_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.secret_input.setPlaceholderText("Master password")
        self.secret_input.clear()
        self.secret_input.setFocus()

    def _on_unlock(self) -> None:
        secret = self.secret_input.text()
        if not secret.strip():
            QMessageBox.warning(self, "Required", "Please enter your password or recovery key.")
            return

        try:
            if self.recovery_cb.isChecked():
                dek = self.storage.unlock_recovery(secret)
                new_pw, ok = QInputDialog.getText(
                    self,
                    "Set New Master Password",
                    "Recovery key verified! Enter a new master password (min 6 chars):",
                    QLineEdit.EchoMode.Password,
                )
                if ok and len(new_pw) >= 6:
                    self.storage.change_master_password(dek, new_pw)
                    QMessageBox.information(self, "Password Updated", "Master password has been reset.")
                elif ok:
                    QMessageBox.warning(
                        self,
                        "Password Unchanged",
                        "Password must be at least 6 characters. Kept existing password.",
                    )
                self.dek = dek
                self.accept()
            else:
                self.dek = self.storage.unlock_password(secret)
                self.accept()
        except CryptoError as exc:
            QMessageBox.critical(self, "Unlock Failed", str(exc))
            self.secret_input.selectAll()
            self.secret_input.setFocus()
