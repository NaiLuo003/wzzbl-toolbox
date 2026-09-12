# coding: utf-8
"""应用配置：主题、背景、界面偏好，持久化到 config.json。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"
BACKGROUNDS_DIR = ROOT / "backgrounds"

THEMES = ("light", "dark", "auto")
BG_MODES = ("color", "image", "video")

DEFAULTS: dict[str, Any] = {
    "theme": "dark",            # light | dark | auto
    "themeColor": "#3D7EFF",
    "cardOpacity": 0.62,        # 卡片不透明度 0.2 ~ 0.95
    "view": "grid",             # grid | list
    "background": {
        "mode": "color",        # color | image | video
        "source": "",           # 绝对路径，或留空使用内置渐变
        "dim": 0.40,            # 遮罩强度，越大越暗（浅色主题下越亮）
        "blur": 0,              # 图片模糊半径 0 ~ 48
        "loop": True,           # 视频循环播放（背景视频始终静音）
    },
    "window": {"width": 1340, "height": 880},
}


def _merge(base: dict, override: dict) -> dict:
    """把 override 合并进 base，缺失的键用默认值补齐。"""
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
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
        self.data = _merge(DEFAULTS, self._read())
        self._normalize()

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _normalize(self) -> None:
        """把非法值拉回默认。

        配置文件是给人手改的，也可能被旧版本写坏（比如 theme 被写成布尔值），
        这里统一兜底，免得界面拿到脏数据后再出问题。
        """
        if self.data.get("theme") not in THEMES:
            self.data["theme"] = DEFAULTS["theme"]

        bg = self.data.setdefault("background", dict(DEFAULTS["background"]))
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
        if not isinstance(self.data.get("themeColor"), str):
            self.data["themeColor"] = DEFAULTS["themeColor"]

        window = self.data.setdefault("window", dict(DEFAULTS["window"]))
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

    def set_background(self, **kwargs) -> None:
        self.data["background"].update(kwargs)
        self.save()
