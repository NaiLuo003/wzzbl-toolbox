# coding: utf-8
"""应用配置：主题、背景、界面偏好，持久化到 config.json。"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

from . import app_root

ROOT = app_root()
CONFIG_FILE = ROOT / "config.json"
BACKGROUNDS_DIR = ROOT / "backgrounds"

THEMES = ("light", "dark", "auto")
BG_MODES = ("color", "image", "video")
DEFAULT_BACKGROUND = "backgrounds/default.jpg"
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULTS: dict[str, Any] = {
    "theme": "dark",            # light | dark | auto
    "themeColor": "#3D7EFF",
    "cardOpacity": 0.62,        # 卡片不透明度 0.2 ~ 0.95
    "view": "grid",             # grid | list
    "background": {
        "mode": "image",        # color | image | video
        # 相对路径按 app_root() 解析；打包/换机器时也能找到内置背景
        "source": DEFAULT_BACKGROUND,
        "dim": 0.50,            # 遮罩强度，越大越暗（浅色主题下越亮）
        "blur": 0,              # 图片模糊半径 0 ~ 48
        "loop": True,           # 视频循环播放（背景视频始终静音）
    },
    "window": {"width": 1340, "height": 880},
}


def _merge(base: dict, override: dict) -> dict:
    """把 override 合并进 base，缺失的键用默认值补齐。

    必须深拷贝 base：否则嵌套的 background / window 会和 DEFAULTS 共用同一个
    dict，修改某个 Config 实例的窗口大小或背景参数会顺手改掉全局默认值，
    下一个 Config 实例就读到脏默认值了。
    """
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _clamp(value, low: float, high: float, fallback: float) -> float:
    """把数值夹到 [low, high]；不是数字就用 fallback。"""
    if isinstance(value, bool):
        return fallback
    try:
        return min(max(float(value), low), high)
    except (TypeError, ValueError):
        return fallback


class Config:
    """极简配置对象：字段式读写，落盘为可读的 JSON。"""

    def __init__(self, path: Path = CONFIG_FILE):
        self.path = path
        raw = self._read()
        self.data = _merge(DEFAULTS, raw)
        self._normalize()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _normalize(self) -> None:
        """把非法值拉回默认。

        配置文件是给人手改的，也可能被旧版本写坏（比如 theme 被写成布尔值），
        这里统一兜底，免得界面拿到脏数据后再出问题。
        """
        if self.data.get("theme") not in THEMES:
            self.data["theme"] = DEFAULTS["theme"]

        bg = self.data.get("background")
        if not isinstance(bg, dict):
            bg = copy.deepcopy(DEFAULTS["background"])
            self.data["background"] = bg
        if bg.get("mode") not in BG_MODES:
            bg["mode"] = "color"
        if not isinstance(bg.get("source"), str):
            bg["source"] = ""
        bg["dim"] = _clamp(bg.get("dim"), 0.0, 0.9, DEFAULTS["background"]["dim"])
        bg["blur"] = int(_clamp(bg.get("blur"), 0, 48, 0))
        bg["loop"] = bool(bg.get("loop", True))

        self.data["cardOpacity"] = _clamp(
            self.data.get("cardOpacity"), 0.2, 0.95, DEFAULTS["cardOpacity"]
        )
        color = self.data.get("themeColor")
        if not isinstance(color, str) or not _HEX_COLOR.match(color):
            self.data["themeColor"] = DEFAULTS["themeColor"]

        window = self.data.get("window")
        if not isinstance(window, dict):
            window = copy.deepcopy(DEFAULTS["window"])
            self.data["window"] = window
        window["width"] = int(_clamp(window.get("width"), 900, 10000, 1340))
        window["height"] = int(_clamp(window.get("height"), 600, 10000, 880))

    def save(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(tmp, self.path)
        except OSError:
            pass

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value, save: bool = True) -> None:
        self.data[key] = value
        if save:
            self.save()

    @property
    def background(self) -> dict:
        return self.data["background"]

    def set_background(self, save: bool = True, **kwargs) -> None:
        self.data["background"].update(kwargs)
        if save:
            self.save()
