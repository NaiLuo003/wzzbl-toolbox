# coding: utf-8
"""条目卡片：自绘半透明圆角背景，悬停有平滑过渡。"""
from __future__ import annotations

import zlib

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import ToolTipFilter, ToolTipPosition

from ..store import Item

CARD_WIDTH = 268
CARD_HEIGHT = 188
RADIUS = 12

# 次要文字色（浅色主题, 深色主题）。浅色下要够深，否则压在亮背景上看不清。
MUTED_TEXT = ("#54617a", "#9aa8bd")
SUBTLE_TEXT = ("#6b7789", "#8d99ac")

# 字体和行高在卡片之间完全一样，缓存起来避免每张卡片重复构造 QFont / QFontMetrics。
_FONT_CACHE: dict[tuple[str, float, object], QFont] = {}
_HEIGHT_CACHE: dict[tuple[str, float, object], int] = {}


def _cached_font(family: str, size_pt: float, weight) -> QFont:
    key = (family, float(size_pt), weight)
    font = _FONT_CACHE.get(key)
    if font is None:
        font = QFont(family, 0)
        font.setPointSizeF(size_pt)
        font.setWeight(weight)
        _FONT_CACHE[key] = font
    return font


def _font_height(font: QFont) -> int:
    key = (font.family(), round(font.pointSizeF(), 2), font.weight())
    height = _HEIGHT_CACHE.get(key)
    if height is None:
        height = QFontMetrics(font).height()
        _HEIGHT_CACHE[key] = height
    return height


def _set_text_color(widget: QWidget, color: QColor) -> None:
    """用 palette 改文字色，不走 setStyleSheet。

    每张卡片有六七个 QLabel，逐个 setStyleSheet 会让 Qt 解析样式表、重建
    QStyleSheetStyle，500 张卡片要好几秒；palette 只是改个颜色值。
    """
    palette = widget.palette()
    palette.setColor(QPalette.WindowText, color)
    palette.setColor(QPalette.Text, color)
    widget.setPalette(palette)


def _rgba(r: int, g: int, b: int, a: int = 255) -> QColor:
    return QColor(r, g, b, a)


def icon_gradient(name: str) -> tuple[QColor, QColor]:
    """按名称生成稳定的渐变色，让每张卡片的图标块有辨识度。"""
    hue = zlib.crc32((name or "?").encode("utf-8")) % 360
    return (
        QColor.fromHsv(hue, 132, 232),
        QColor.fromHsv((hue + 38) % 360, 168, 176),
    )


def paint_panel(
    painter: QPainter,
    rect: QRectF,
    dark: bool,
    opacity: float,
    hover: float = 0.0,
    radius: int = RADIUS,
) -> None:
    """半透明圆角面板。卡片、设置分组都用它，保证观感一致。"""
    painter.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)

    if dark:
        alpha = int(255 * (0.22 + 0.52 * opacity))
        base = QColor(18, 22, 30)
        lift = 18
    else:
        alpha = int(255 * (0.34 + 0.54 * opacity))
        base = QColor(255, 255, 255)
        lift = 12

    fill = QColor(base)
    fill.setAlpha(min(255, alpha + int(lift * hover)))
    painter.fillPath(path, fill)

    border = QColor(255, 255, 255)
    border.setAlpha(int((46 if dark else 34) + 70 * hover))
    painter.setPen(QPen(border, 1))
    painter.drawPath(path)

    if hover > 0.01:
        sheen = QColor(255, 255, 255)
        sheen.setAlphaF(0.055 * hover)
        fade = QColor(255, 255, 255)
        fade.setAlphaF(0.0)
        glow = QLinearGradient(rect.topLeft(), rect.bottomRight())
        glow.setColorAt(0.0, sheen)
        glow.setColorAt(0.55, fade)
        painter.fillPath(path, glow)


class TagChip(QLabel):
    """小胶囊标签。"""

    def __init__(self, text: str, dark: bool, parent=None):
        super().__init__(f"#{text}", parent)
        self.setFont(_cached_font(self.font().family(), 8, QFont.Normal))
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(19)
        self.setContentsMargins(2, 0, 2, 0)
        self._dark = dark
        _set_text_color(
            self,
            _rgba(235, 240, 250, 190) if dark else _rgba(40, 52, 72, 180),
        )

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        _set_text_color(
            self,
            _rgba(235, 240, 250, 190) if dark else _rgba(40, 52, 72, 180),
        )


class StarButton(QLabel):
    """卡片右上角的收藏星标。

    press 和 release 都必须吃掉。只覆盖 mousePressEvent 是不够的：QLabel 的
    release 默认 ignore 该事件，会冒泡到卡片上，于是点一下收藏顺手把工具也启动了。
    """

    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            event.accept()
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)


class IconBadge(QWidget):
    """卡片左上角的圆角图标块：渐变底 + 首字符。"""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(42, 42)
        self._text = (text or "?").strip()[:1].upper()
        self._c1, self._c2 = icon_gradient(text)
        self._font = _cached_font(self.font().family(), 15, QFont.DemiBold)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        path = QPainterPath()
        path.addRoundedRect(rect, 11, 11)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, self._c1)
        gradient.setColorAt(1.0, self._c2)
        painter.fillPath(path, gradient)

        painter.setPen(QColor(255, 255, 255, 240))
        painter.setFont(self._font)
        painter.drawText(rect, Qt.AlignCenter, self._text)
        painter.end()


class ItemCard(QFrame):
    """一张条目卡片。单击执行主操作，悬停浮出操作按钮。"""

    activated = Signal(object)          # 主操作：启动 / 打开
    edit_requested = Signal(object)
    delete_requested = Signal(object)
    favorite_toggled = Signal(object)
    reveal_requested = Signal(object)
    copy_requested = Signal(object)
    menu_requested = Signal(object, object)   # (item, 全局坐标)

    def __init__(self, item: Item, dark: bool = True, card_opacity: float = 0.62, parent=None):
        super().__init__(parent)
        self.item = item
        self._dark = dark
        self._card_opacity = card_opacity
        self._hover = 0.0
        self._pressed = False
        self._chips: list[TagChip] = []
        self._anim: QPropertyAnimation | None = None
        self._tag_h = 19
        self._fav_shown = item.favorite
        self._sig = self._content_signature()

        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        self._build()
        self._apply_theme(dark, card_opacity)

    # ---------- 构建 ----------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)
        outer.setSpacing(9)

        # 顶部：图标 + 标题区
        header = QHBoxLayout()
        header.setSpacing(11)

        self.badge = IconBadge(self.item.name, self)
        header.addWidget(self.badge, 0, Qt.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.setContentsMargins(0, 1, 0, 0)

        self.title = QLabel(self)
        self.title.setFont(self._font(10.5, QFont.DemiBold))

        self.subtitle = QLabel(self.item.subtitle, self)
        self.subtitle.setFont(self._font(8))

        text_col.addWidget(self.title)
        text_col.addWidget(self.subtitle)
        header.addLayout(text_col, 1)

        self.fav = StarButton(self)
        self.fav.setAlignment(Qt.AlignCenter)
        self.fav.setFont(self._font(11))
        self.fav.setCursor(Qt.PointingHandCursor)
        self.fav.setToolTip("收藏 / 取消收藏")
        # 默认 tooltip 是系统样式的黑方块，跟整体不搭，换成 Fluent 风格的
        self._fav_tip = ToolTipFilter(self.fav, 300, ToolTipPosition.TOP)
        self.fav.installEventFilter(self._fav_tip)
        self.fav.clicked.connect(lambda: self.favorite_toggled.emit(self.item))
        header.addWidget(self.fav, 0, Qt.AlignTop)

        outer.addLayout(header)

        # 描述
        self.desc = QLabel(self)
        self.desc.setFont(self._font(8.5))
        self.desc.setWordWrap(False)
        outer.addWidget(self.desc)

        # 标签
        self.tag_row = QHBoxLayout()
        self.tag_row.setSpacing(5)
        self.tag_row.setContentsMargins(0, 0, 0, 0)
        self.tag_row.addStretch(1)
        outer.addLayout(self.tag_row)

        outer.addStretch(1)

        # 底部操作区
        self.footer = QWidget(self)
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(8)

        self.action_hint = QLabel(self.footer)
        self.action_hint.setFont(self._font(8.5, QFont.DemiBold))
        footer_layout.addWidget(self.action_hint, 1)

        self.hint_more = QLabel("右键更多", self.footer)
        self.hint_more.setFont(self._font(7.5))
        footer_layout.addWidget(self.hint_more, 0, Qt.AlignRight | Qt.AlignVCenter)

        outer.addWidget(self.footer)

        self._apply_metrics()
        self._sync_content()
        self._sig = self._content_signature()

    def _font(self, size_pt: float, weight=QFont.Normal) -> QFont:
        return _cached_font(self.font().family(), size_pt, weight)

    def _apply_metrics(self) -> None:
        """按字体实际行高排布，别用写死的像素。

        高 DPI 缩放或系统放大文本时，字体会变高，写死的高度会把文字挤出自己的
        格子、压在相邻元素上。这里一律取「原设计值」和「字体实际需要」的较大者。
        """
        title_h = _font_height(self.title.font())
        sub_h = _font_height(self.subtitle.font())
        desc_h = _font_height(self.desc.font())
        hint_h = _font_height(self.action_hint.font())

        self.title.setFixedHeight(max(21, title_h + 5))
        self.subtitle.setFixedHeight(max(16, sub_h + 3))
        self.desc.setFixedHeight(max(20, desc_h + 4))
        self.fav.setFixedSize(max(20, hint_h + 6), max(20, hint_h + 6))

        tag_h = max(19, _font_height(self.font()) + 6)
        self._tag_h = tag_h
        self.footer.setFixedHeight(max(24, hint_h + 8))
        self.badge.setFixedSize(42, 42)

        header_h = max(42, title_h + sub_h + 7)
        total = (
            14 + header_h + 9 + self.desc.height() + 9 + tag_h + 9
            + 16 + 9 + self.footer.height() + 12
        )
        self.setFixedSize(CARD_WIDTH, max(CARD_HEIGHT, total))

    # ---------- 内容与主题 ----------

    def _content_signature(self) -> tuple:
        item = self.item
        return (
            item.name,
            item.type,
            item.category,
            tuple(item.tags),
            item.desc,
            item.url,
            item.path,
            item.cmd,
            item.terminal,
        )

    def _sync_content(self) -> None:
        item = self.item
        # 可用宽度按实际控件算，别写死，否则字体一变就会溢出或过早省略
        avail = max(
            80, CARD_WIDTH - 16 * 2 - self.badge.width() - 11 - self.fav.width() - 6
        )
        self.title.setText(
            QFontMetrics(self.title.font()).elidedText(
                item.name or "(未命名)", Qt.ElideRight, avail
            )
        )

        summary = item.desc or item.url or item.path or "—"
        self.desc.setText(
            QFontMetrics(self.desc.font()).elidedText(
                summary, Qt.ElideRight, CARD_WIDTH - 16 * 2
            )
        )

        while self.tag_row.count() > 1:
            child = self.tag_row.takeAt(0)
            widget = child.widget() if child is not None else None
            if widget is not None:
                widget.deleteLater()
        self._chips.clear()

        for tag in item.tags[:3]:
            chip = TagChip(tag, self._dark, self)
            chip.setFixedHeight(self._tag_h)
            self.tag_row.insertWidget(self.tag_row.count() - 1, chip)
            self._chips.append(chip)

        if item.terminal:
            # 提前告诉用户这一条会弹出控制台窗口
            self.action_hint.setText("▶  终端启动")
        elif item.is_local:
            self.action_hint.setText("▶  启动")
        else:
            self.action_hint.setText("↗  打开")

        self._sig = self._content_signature()

    def _hint_color(self, emphasized: bool) -> str:
        """底部操作文字的颜色。

        用不透明色，不用半透明。半透明文字在非整数 DPI 缩放下会发虚，
        8.5pt 这种小字号尤其明显。
        """
        if self._dark:
            return "#eef3fa" if emphasized else "#7f8b9e"
        return "#141c2b" if emphasized else "#77839a"

    def _apply_theme(self, dark: bool, card_opacity: float) -> None:
        self._dark = dark
        self._card_opacity = card_opacity

        title_color = QColor("#f2f5fa" if dark else "#1b2434")
        sub_color = _rgba(226, 233, 245, 150) if dark else _rgba(52, 66, 88, 150)
        desc_color = _rgba(219, 228, 242, 185) if dark else _rgba(44, 58, 80, 190)
        hint_color = QColor(self._hint_color(self._hover > 0.5))

        _set_text_color(self.title, title_color)
        _set_text_color(self.subtitle, sub_color)
        _set_text_color(self.desc, desc_color)
        _set_text_color(self.action_hint, hint_color)
        _set_text_color(self.hint_more, hint_color)
        self.refresh_favorite()

        for chip in self._chips:
            chip.set_dark(dark)

        self.update()

    def refresh_favorite(self) -> None:
        hint = QColor(self._hint_color(self._hover > 0.5))
        color = QColor("#ffcf4d") if self.item.favorite else hint
        _set_text_color(self.fav, color)
        self.fav.setText("★" if self.item.favorite else "☆")
        self._fav_shown = self.item.favorite

    def set_dark(self, dark: bool, card_opacity: float | None = None) -> None:
        opacity = card_opacity if card_opacity is not None else self._card_opacity
        if dark == self._dark and opacity == self._card_opacity:
            return
        self._apply_theme(dark, opacity)

    def update_item(self, item: Item) -> None:
        """复用卡片时同步数据；内容没变就只切一下收藏状态。"""
        self.item = item
        if self._content_signature() != self._sig:
            self._apply_metrics()
            self._sync_content()
        if item.favorite != self._fav_shown:
            self.refresh_favorite()

    def refresh(self) -> None:
        """数据被外部改动后刷新显示。"""
        self.subtitle.setText(self.item.subtitle)
        self._apply_metrics()
        self._sync_content()
        self._apply_theme(self._dark, self._card_opacity)

    # ---------- 悬停动画 ----------

    def get_hover(self) -> float:
        return self._hover

    def set_hover(self, value: float) -> None:
        self._hover = value
        self.update()

    hoverProgress = Property(float, get_hover, set_hover)

    def _ensure_anim(self) -> QPropertyAnimation:
        if self._anim is None:
            self._anim = QPropertyAnimation(self, b"hoverProgress", self)
            self._anim.setDuration(150)
            self._anim.setEasingCurve(QEasingCurve.OutCubic)
        return self._anim

    def _set_hint_emphasis(self, on: bool) -> None:
        """悬停时把底部操作文字提亮，主操作再加粗一档，一眼看到能点什么。"""
        color = QColor(self._hint_color(on))
        # 同字号换字重，行高不变，不会引起重排
        self.action_hint.setFont(
            self._font(8.5, QFont.DemiBold if on else QFont.Normal)
        )
        _set_text_color(self.action_hint, color)
        _set_text_color(self.hint_more, color)
        if not self.item.favorite:
            _set_text_color(self.fav, color)

    def enterEvent(self, event):
        anim = self._ensure_anim()
        anim.stop()
        anim.setEndValue(1.0)
        anim.start()
        self._set_hint_emphasis(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        # 鼠标挪到卡片里的子控件（星标、图标块）上时也会收到 leave，
        # 这时不该取消悬停态，否则光标一碰星标整个卡片就暗下去
        if self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            return
        if self._anim is not None:
            self._anim.stop()
            self._anim.setEndValue(0.0)
            self._anim.start()
        self._set_hint_emphasis(False)
        super().leaveEvent(event)

    # ---------- 绘制 ----------

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_panel(
            painter,
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
            self._dark,
            self._card_opacity,
            self._hover,
        )
        painter.end()

    # ---------- 交互 ----------

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        was_pressed = self._pressed
        self._pressed = False
        if event.button() == Qt.LeftButton and was_pressed:
            self.activated.emit(self.item)
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        self.menu_requested.emit(self.item, event.globalPos())
        event.accept()

    def sizeHint(self) -> QSize:
        # 尺寸由 _apply_metrics 按字体算出来，用 setFixedSize 固定住
        return self.minimumSize()
