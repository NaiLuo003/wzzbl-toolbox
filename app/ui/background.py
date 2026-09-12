# coding: utf-8
"""背景层：支持纯色渐变 / 图片 / 视频，独立于内容重绘。

作为一个铺满窗口的底层 QWidget 存在，这样视频每帧只重绘自己，
不会带着整页卡片一起重绘。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene, QWidget

from ..config import Config

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".jfif"}
VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v", ".flv"}

# 图片预缩放到窗口尺寸的多少倍（超过就缩小，省内存）
_IMAGE_HEADROOM = 1.2


def _cover_source(src: QSize, dst: QSize) -> QRectF:
    """cover 模式：算出该从原图取哪一块，才能等比铺满目标区域。"""
    if src.width() <= 0 or src.height() <= 0 or dst.width() <= 0 or dst.height() <= 0:
        return QRectF()
    scale = max(dst.width() / src.width(), dst.height() / src.height())
    width = dst.width() / scale
    height = dst.height() / scale
    return QRectF(
        (src.width() - width) / 2.0,
        (src.height() - height) / 2.0,
        width,
        height,
    )


def blur_image(image: QImage, radius: int) -> QImage:
    """用 QGraphicsBlurEffect 离屏渲染出模糊图。只在切换背景时跑一次。"""
    if radius <= 0 or image.isNull():
        return image

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(image))
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius)
    effect.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    result = QImage(image.size(), QImage.Format_ARGB32_Premultiplied)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    scene.render(painter)
    painter.end()
    scene.clear()
    return result


class BackgroundManager(QObject):
    """持有当前背景资源，并在有变化时通知背景层重绘。"""

    changed = Signal()

    def __init__(self, config: Config, parent=None):
        super().__init__(parent)
        self.config = config
        self.image: QImage | None = None       # 静态图片（纯色模式为 None）
        self.frame: QImage | None = None       # 视频当前帧
        self.error: str = ""
        self._player = None
        self._sink = None
        self._target_size = QSize(0, 0)

    # ---------- 加载 ----------

    def apply(self, target_size: QSize) -> None:
        """按当前配置（重新）加载背景。"""
        self._target_size = target_size
        cfg = self.config.background
        mode = cfg.get("mode", "color")
        source = cfg.get("source", "")

        self._teardown_player()
        self.image = None
        self.frame = None
        self.error = ""

        if mode == "image" and source:
            self._load_image(source)
        elif mode == "video" and source:
            self._load_video(source, cfg)

        self.changed.emit()

    def _load_image(self, source: str) -> None:
        path = Path(source)
        if not path.exists():
            self.error = f"找不到背景图片：{path}"
            return

        img = QImage(str(path))
        if img.isNull():
            self.error = f"无法解码这张图片：{path.name}"
            return

        # 预缩放，避免超大图常驻内存
        limit = QSize(
            int(max(self._target_size.width(), 1280) * _IMAGE_HEADROOM),
            int(max(self._target_size.height(), 720) * _IMAGE_HEADROOM),
        )
        if img.width() > limit.width() or img.height() > limit.height():
            img = img.scaled(limit, Qt.KeepAspectRatio, Qt.SmoothTransformation)

        radius = int(self.config.background.get("blur", 0) or 0)
        self.image = blur_image(img, radius) if radius else img

    def _load_video(self, source: str, cfg: dict) -> None:
        path = Path(source)
        if not path.exists():
            self.error = f"找不到背景视频：{path}"
            return

        try:
            from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
        except ImportError:
            self.error = "当前 PySide6 未包含 QtMultimedia，无法播放视频背景"
            return

        self._player = QMediaPlayer(self)
        self._sink = QVideoSink(self)
        self._player.setVideoSink(self._sink)
        self._player.setAudioOutput(None)
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._player.errorOccurred.connect(
            lambda *_: setattr(self, "error", "视频播放失败，请换一个文件或格式")
        )

        if cfg.get("loop", True):
            try:
                self._player.setLoops(QMediaPlayer.Infinite)
            except (AttributeError, TypeError):
                pass

        self._player.setSource(path.as_uri())
        self._player.play()

    def _teardown_player(self) -> None:
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
            self._player.deleteLater()
        self._player = None
        self._sink = None

    def stop(self) -> None:
        self._teardown_player()

    # ---------- 视频帧 ----------

    def _on_frame(self, frame) -> None:
        try:
            if not frame.isValid():
                return
            image = frame.toImage()
        except Exception:
            return
        if image.isNull():
            return
        self.frame = image
        self.changed.emit()

    def set_playing(self, playing: bool) -> None:
        if self._player is None:
            return
        if playing:
            self._player.play()
        else:
            self._player.pause()

    @property
    def has_video(self) -> bool:
        return self._player is not None

    # ---------- 绘制 ----------

    def paint(self, painter: QPainter, rect, is_dark: bool) -> None:
        """把背景铺满 rect，再叠一层遮罩保证前景可读。"""
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        source = self.frame if self.frame is not None else self.image
        if source is not None and not source.isNull():
            target = QRectF(rect)
            src_rect = _cover_source(source.size(), QSize(rect.width(), rect.height()))
            painter.drawImage(target, source, src_rect)
        else:
            self._paint_fallback(painter, rect, is_dark)

        self._paint_scrim(painter, rect, is_dark)

    def _paint_fallback(self, painter: QPainter, rect, is_dark: bool) -> None:
        """没有图片/视频时的内置渐变，保证空背景也好看。"""
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if is_dark:
            gradient.setColorAt(0.0, QColor("#12161f"))
            gradient.setColorAt(0.5, QColor("#1a2130"))
            gradient.setColorAt(1.0, QColor("#0e1219"))
        else:
            gradient.setColorAt(0.0, QColor("#eef3fb"))
            gradient.setColorAt(0.5, QColor("#e4ecf8"))
            gradient.setColorAt(1.0, QColor("#f4f7fc"))
        painter.fillRect(rect, gradient)

    def _paint_scrim(self, painter: QPainter, rect, is_dark: bool) -> None:
        """遮罩：整体压暗（或提亮）+ 顶部加重，保证标题栏和导航文字清晰。"""
        if self.image is None and self.frame is None:
            return

        dim = float(self.config.background.get("dim", 0.4) or 0.0)
        base = QColor(0, 0, 0) if is_dark else QColor(255, 255, 255)
        # 浅色主题的白色遮罩是"洗白"，比深色的压暗更吃背景细节，减一档
        if not is_dark:
            dim *= 0.62

        if dim > 0:
            tint = QColor(base)
            tint.setAlphaF(min(dim, 0.95))
            painter.fillRect(rect, tint)

        # 顶部与底部的轻微渐变，制造纵深
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        edge = QColor(base)
        edge.setAlphaF(min(0.32 + dim * 0.2, 0.85))
        middle = QColor(base)
        middle.setAlphaF(dim * 0.55)
        gradient.setColorAt(0.0, edge)
        gradient.setColorAt(0.22, middle)
        gradient.setColorAt(1.0, edge)
        painter.fillRect(rect, gradient)


class BackgroundLayer(QWidget):
    """铺满窗口最底层的画布，只负责把 BackgroundManager 的内容画出来。"""

    def __init__(self, manager: BackgroundManager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.is_dark = True
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.manager.changed.connect(self.update)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.manager.paint(painter, self.rect(), self.is_dark)
        painter.end()
