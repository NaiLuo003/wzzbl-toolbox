# coding: utf-8
"""为指针变量工具箱 —— 本地工具与 Web 资料管理器。"""
from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "为指针变量工具箱"
APP_CODENAME = "贾宝玉版"
APP_VERSION = "1.2"
APP_TITLE = f"{APP_NAME} · {APP_CODENAME}"

# Nuitka 编译后会给模块注入 __compiled__；PyInstaller 那类会设 sys.frozen
IS_FROZEN = "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """数据根目录。

    源码运行时是项目根目录；打包成 exe 后必须是 exe 所在目录——否则
    data.json / config.json 会写进临时解包目录，程序一关数据就没了。
    """
    if IS_FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent
