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


def _install_crash_log() -> None:
    """把未捕获的异常写到程序旁边的 error.log。

    打包成 exe 后没有控制台，真出错时用户只看到窗口闪一下就没了，
    留份日志才有得查。
    """
    import traceback

    from . import app_root

    def hook(exc_type, exc_value, exc_tb):
        try:
            (app_root() / "error.log").write_text(
                "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
                encoding="utf-8",
            )
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


def _pick_font() -> QFont:
    families = set(QFontDatabase.families())
    for name in PREFERRED_FONTS:
        if name in families:
            font = QFont(name, 9)
            font.setStyleStrategy(QFont.PreferAntialias)
            return font
    return QFont("", 9)


def main() -> int:
    _install_crash_log()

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
