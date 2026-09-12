# coding: utf-8
"""应用入口。"""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from . import APP_NAME, APP_VERSION
from .config import Config
from .store import Store
from .ui.window import create_window

PREFERRED_FONTS = (
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "PingFang SC",
    "Noto Sans CJK SC",
    "Segoe UI",
)


def _pick_font() -> QFont:
    families = set(QFontDatabase.families())
    for name in PREFERRED_FONTS:
        if name in families:
            font = QFont(name, 9)
            font.setStyleStrategy(QFont.PreferAntialias)
            return font
    return QFont("", 9)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setFont(_pick_font())

    config = Config()
    store = Store()
    window = create_window(store, config)
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
