"""Application entry point for Personal Diary."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from src.storage import DiaryStorage, TokenStore
from src.theme import build_stylesheet
from src.ui.lock_dialog import LockDialog
from src.ui.main_window import MainWindow
from src.ui.setup_dialog import SetupDialog


class DiaryApplicationController:
    """Coordinates first-run setup, lock/unlock flow, and main window lifecycle."""

    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.storage = DiaryStorage()
        self.token_store = TokenStore()
        self.window: MainWindow | None = None

    def start(self) -> int:
        config = self.storage.load_config()
        self.app.setStyleSheet(build_stylesheet(config.theme))

        if not self.storage.vault_exists():
            setup = SetupDialog(self.storage, self.token_store)
            if setup.exec() != SetupDialog.DialogCode.Accepted or setup.dek is None:
                return 0
            dek = setup.dek
        else:
            dek = self._prompt_unlock()
            if dek is None:
                return 0

        self.window = MainWindow(
            self.storage,
            self.token_store,
            dek,
            on_lock_callback=self._handle_lock,
        )
        self.window.show()
        return self.app.exec()

    def _prompt_unlock(self) -> bytes | None:
        config = self.storage.load_config()
        self.app.setStyleSheet(build_stylesheet(config.theme))
        lock = LockDialog(self.storage)
        if lock.exec() == LockDialog.DialogCode.Accepted and lock.dek is not None:
            return lock.dek
        return None

    def _handle_lock(self) -> None:
        dek = self._prompt_unlock()
        if dek is None:
            self.app.quit()
            return
        if self.window is not None:
            self.window.resume_with_dek(dek)


def _resource_path(relative: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("Personal Diary")
    app.setOrganizationName("PersonalDiary")

    icon_path = _resource_path("assets/app_icon.png")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    controller = DiaryApplicationController(app)
    return controller.start()


if __name__ == "__main__":
    sys.exit(main())
