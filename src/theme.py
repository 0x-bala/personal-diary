"""Modern light & dark QSS themes and crisp programmatic SVG icons."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


_SVG_PATHS: dict[str, str] = {
    "plus": '<path d="M12 5v14M5 12h14" stroke="COLOR" stroke-width="2.2" stroke-linecap="round"/>',
    "trash": '<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14" stroke="COLOR" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "restore": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5" stroke="COLOR" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "sync": '<path d="M21 12a9 9 0 0 0-15.5-6.3L3 8m0-5v5h5M3 12a9 9 0 0 0 15.5 6.3L21 16m0 5v-5h-5" stroke="COLOR" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2" stroke="COLOR" stroke-width="1.9" fill="none"/><path d="M8 11V7a4 4 0 0 1 8 0v4" stroke="COLOR" stroke-width="1.9" stroke-linecap="round" fill="none"/>',
    "sun": '<circle cx="12" cy="12" r="4" stroke="COLOR" stroke-width="1.9" fill="none"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" stroke="COLOR" stroke-width="1.9" stroke-linecap="round"/>',
    "moon": '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" stroke="COLOR" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    "settings": '<circle cx="12" cy="12" r="3" stroke="COLOR" stroke-width="1.9" fill="none"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" stroke="COLOR" stroke-width="1.7" fill="none"/>',
    "pdf": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" stroke="COLOR" stroke-width="1.9" fill="none"/><path d="M14 2v6h6M8 13h8M8 17h5" stroke="COLOR" stroke-width="1.9" stroke-linecap="round"/>',
    "bold": '<path d="M6 4h8a4 4 0 0 1 0 8H6zM6 12h9a4 4 0 0 1 0 8H6z" stroke="COLOR" stroke-width="2.2" stroke-linejoin="round" fill="none"/>',
    "italic": '<path d="M19 4h-9M14 20H5M15 4L9 20" stroke="COLOR" stroke-width="2.1" stroke-linecap="round"/>',
    "underline": '<path d="M6 4v6a6 6 0 0 0 12 0V4M4 20h16" stroke="COLOR" stroke-width="2.1" stroke-linecap="round" fill="none"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11" stroke="COLOR" stroke-width="2.1" stroke-linecap="round"/><circle cx="4.5" cy="6" r="1.3" fill="COLOR"/><circle cx="4.5" cy="12" r="1.3" fill="COLOR"/><circle cx="4.5" cy="18" r="1.3" fill="COLOR"/>',
    "search": '<circle cx="11" cy="11" r="7" stroke="COLOR" stroke-width="1.9" fill="none"/><path d="m20 20-3.5-3.5" stroke="COLOR" stroke-width="1.9" stroke-linecap="round"/>',
}


def make_icon(name: str, color: str = "#E2E8F0", size: int = 18) -> QIcon:
    """Render an inline SVG icon cleanly at the requested pixel size."""
    body = _SVG_PATHS.get(name, "")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'{body.replace("COLOR", color)}'
        f"</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


DARK_PALETTE = {
    "bg": "#161618",
    "surface": "#1E1E22",
    "surface_alt": "#1A1A1E",
    "card": "#25252A",
    "card_hover": "#2D2D34",
    "border": "#313138",
    "text": "#ECEAE4",
    "muted": "#9A958D",
    "accent": "#4E8D74",
    "accent_hover": "#3F7861",
    "danger": "#D9534F",
    "danger_hover": "#C9302C",
    "success": "#52A47A",
    "warning": "#D49B42",
    "icon": "#E4E1DA",
}

LIGHT_PALETTE = {
    "bg": "#F4F1EA",
    "surface": "#FFFDF9",
    "surface_alt": "#FAF7F2",
    "card": "#F7F4EE",
    "card_hover": "#ECE7DC",
    "border": "#E3DDD2",
    "text": "#262320",
    "muted": "#78716A",
    "accent": "#2F6B55",
    "accent_hover": "#245443",
    "danger": "#C0392B",
    "danger_hover": "#A93226",
    "success": "#2F6B55",
    "warning": "#B7791F",
    "icon": "#2E2A26",
}


def get_palette(theme: str) -> dict[str, str]:
    return LIGHT_PALETTE if theme == "light" else DARK_PALETTE


def build_stylesheet(theme: str) -> str:
    """Return a full modern QSS stylesheet for either 'dark' or 'light' theme."""
    p = get_palette(theme)
    return f"""
    QWidget {{
        background-color: {p['bg']};
        color: {p['text']};
        font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QFrame#CardPanel {{
        background-color: {p['surface']};
        border: 1px solid {p['border']};
        border-radius: 14px;
    }}
    QFrame#StatusBarCard {{
        background-color: {p['surface_alt']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 4px 8px;
    }}
    QFrame#ToolbarBar {{
        background-color: {p['surface_alt']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QFrame#EntryCard {{
        background-color: {p['card']};
        border: 1px solid {p['border']};
        border-radius: 9px;
    }}
    QFrame#EntryCard:hover {{
        background-color: {p['card_hover']};
        border-color: {p['accent']};
    }}
    QSplitter::handle {{
        background-color: transparent;
    }}
    QSplitter::handle:hover {{
        background-color: {p['border']};
        border-radius: 3px;
    }}
    QLabel, QCheckBox, QRadioButton {{
        background-color: transparent;
    }}
    QTabWidget::pane {{
        border: 1px solid {p['border']};
        border-radius: 10px;
        background-color: {p['bg']};
        padding: 8px;
    }}
    QTabBar::tab {{
        background-color: {p['surface']};
        color: {p['muted']};
        border: 1px solid {p['border']};
        border-bottom: none;
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
        padding: 7px 14px;
        margin-right: 4px;
        font-weight: 600;
    }}
    QTabBar::tab:selected {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border-color: {p['accent']};
    }}
    QLabel#MutedLabel {{
        color: {p['muted']};
        font-size: 12px;
    }}
    QLabel#HeaderTitle {{
        font-family: "Georgia", "Segoe UI", serif;
        font-size: 20px;
        font-weight: 700;
    }}
    QLabel#ClockLabel {{
        font-size: 18px;
        font-weight: 600;
        color: {p['accent']};
    }}
    QLineEdit, QTextEdit, QComboBox, QDateEdit, QTimeEdit, QSpinBox {{
        background-color: {p['surface_alt']};
        color: {p['text']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 6px 10px;
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus {{
        border: 1.5px solid {p['accent']};
    }}
    QLineEdit#EntryTitleInput {{
        background-color: transparent;
        border: none;
        border-bottom: 1.5px solid {p['border']};
        border-radius: 0px;
        padding: 6px 2px 8px 2px;
        font-family: "Georgia", "Segoe UI Variable", serif;
        font-size: 20px;
        font-weight: 700;
    }}
    QLineEdit#EntryTitleInput:focus {{
        border: none;
        border-bottom: 2px solid {p['accent']};
    }}
    QTextEdit#DiaryEditor {{
        background-color: {p['surface_alt']};
        border: 1px solid {p['border']};
        border-radius: 12px;
        padding: 18px 20px;
        font-size: 14.5px;
        line-height: 1.65;
    }}
    QPushButton {{
        background-color: {p['card']};
        color: {p['text']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        padding: 7px 12px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {p['card_hover']};
        border-color: {p['accent']};
    }}
    QPushButton:checked {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border-color: {p['accent']};
    }}
    QPushButton#PrimaryButton {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: none;
    }}
    QPushButton#PrimaryButton:hover {{
        background-color: {p['accent_hover']};
    }}
    QPushButton#DangerButton {{
        background-color: transparent;
        color: {p['danger']};
        border: 1px solid {p['danger']};
    }}
    QPushButton#DangerButton:hover {{
        background-color: {p['danger']};
        color: #FFFFFF;
    }}
    QListWidget {{
        background-color: transparent;
        border: none;
        outline: none;
    }}
    QListWidget::item {{
        background-color: {p['card']};
        color: {p['text']};
        border: 1px solid {p['border']};
        border-radius: 10px;
        padding: 11px 12px;
        margin-bottom: 7px;
    }}
    QListWidget::item:hover {{
        background-color: {p['card_hover']};
        color: {p['text']};
        border-color: {p['accent']};
    }}
    QListWidget::item:selected {{
        background-color: {p['card_hover']};
        color: {p['text']};
        border: 1.5px solid {p['accent']};
        border-left: 4px solid {p['accent']};
    }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{
        background-color: {p['card']};
        border-top-left-radius: 8px;
        border-top-right-radius: 8px;
        padding: 4px;
    }}
    QCalendarWidget QToolButton {{
        color: {p['text']};
        background-color: transparent;
        border-radius: 6px;
        padding: 4px 8px;
        font-weight: 600;
    }}
    QCalendarWidget QToolButton:hover {{
        background-color: {p['card_hover']};
    }}
    QCalendarWidget QWidget {{
        alternate-background-color: {p['surface_alt']};
        background-color: {p['surface']};
        color: {p['text']};
    }}
    QCalendarWidget QAbstractItemView:enabled {{
        selection-background-color: {p['accent']};
        selection-color: #FFFFFF;
        border-radius: 4px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {p['border']};
        border-radius: 4px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    """
