# coding: utf-8
"""设置页：外观、背景、数据。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ColorPickerButton,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PushButton,
    SegmentedWidget,
    Slider,
    SmoothScrollArea,
    StrongBodyLabel,
    SwitchButton,
    TitleLabel,
)

from ...config import BACKGROUNDS_DIR, ROOT
from ...services import import_bookmarks
from ..card import MUTED_TEXT, RADIUS, paint_panel

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".jfif"}
VIDEO_SUFFIXES = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v", ".flv"}


class TranslucentPanel(QWidget):
    """半透明圆角面板，设置分组用。"""

    def __init__(self, parent=None, dark: bool = True, opacity: float = 0.62):
        super().__init__(parent)
        self._dark = dark
        self._opacity = opacity
        self.setAttribute(Qt.WA_StyledBackground, False)

    def set_theme(self, dark: bool, opacity: float) -> None:
        self._dark = dark
        self._opacity = opacity
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        rect = self.rect().adjusted(0, 0, -1, -1)
        paint_panel(painter, rect, self._dark, self._opacity, radius=RADIUS)
        painter.end()


class SettingsGroup(QWidget):
    """一个设置分组：标题 + 半透明面板 + 若干行。"""

    def __init__(self, title: str, window, parent=None):
        super().__init__(parent)
        self.window = window

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(7)

        self.title = StrongBodyLabel(title, self)
        root.addWidget(self.title)

        self.panel = TranslucentPanel(
            self,
            dark=window.is_dark,
            opacity=float(window.config.get("cardOpacity", 0.62)),
        )
        self.body = QVBoxLayout(self.panel)
        self.body.setContentsMargins(18, 14, 18, 14)
        self.body.setSpacing(13)
        root.addWidget(self.panel)

    def add_row(self, label: str, widget: QWidget, hint: str = "") -> QWidget:
        row = QWidget(self.panel)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        text_col.setContentsMargins(0, 0, 0, 0)
        name = BodyLabel(label, row)
        text_col.addWidget(name)
        if hint:
            note = CaptionLabel(hint, row)
            note.setTextColor(*MUTED_TEXT)
            note.setWordWrap(True)
            text_col.addWidget(note)
        layout.addLayout(text_col, 1)
        layout.addWidget(widget, 0, Qt.AlignRight | Qt.AlignVCenter)

        self.body.addWidget(row)
        return row

    def add_widget(self, widget: QWidget) -> None:
        self.body.addWidget(widget)

    def apply_theme(self, dark: bool, opacity: float) -> None:
        self.panel.set_theme(dark, opacity)


class SettingsPage(QWidget):
    """设置页。所有改动即时生效并写入 config.json。"""

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.config = window.config
        self._loading = True

        self._build()
        self._load_values()
        self._loading = False

        # 滑块、取色器会连续触发很多次回调；配置先在内存更新，落盘防抖
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(260)
        self._save_timer.timeout.connect(self.config.save)

        self.setStyleSheet("SettingsPage{background: transparent;}")

    # ---------- 构建 ----------

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QWidget(self)
        head_layout = QVBoxLayout(head)
        head_layout.setContentsMargins(30, 22, 30, 8)
        head_layout.setSpacing(1)
        head_layout.addWidget(TitleLabel("设置", head))
        hint = CaptionLabel("外观、背景与数据管理", head)
        hint.setTextColor(*MUTED_TEXT)
        head_layout.addWidget(hint)
        root.addWidget(head)

        self.scroll = SmoothScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(SmoothScrollArea.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background: transparent; border: none;}")
        self.scroll.viewport().setStyleSheet("background: transparent;")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        column = QVBoxLayout(body)
        column.setContentsMargins(30, 6, 30, 30)
        column.setSpacing(22)

        column.addWidget(self._build_appearance())
        column.addWidget(self._build_background())
        column.addWidget(self._build_data())
        column.addStretch(1)

        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)

        # 模糊是 CPU 密集操作，拖滑块时防抖
        self._blur_timer = QTimer(self)
        self._blur_timer.setSingleShot(True)
        self._blur_timer.setInterval(420)
        self._blur_timer.timeout.connect(self.window.apply_background)

    # ---- 外观 ----

    def _build_appearance(self) -> SettingsGroup:
        group = SettingsGroup("外观", self.window, self)

        self.theme_seg = SegmentedWidget(group.panel)
        self.theme_seg.setFixedWidth(270)
        for key, text in (("light", "浅色"), ("dark", "深色"), ("auto", "跟随系统")):
            # 用 *_ 吃掉信号自带的参数：SegmentedItem.clicked 带一个 bool，
            # 若写成 lambda k=key 会被它顶掉默认值，主题就切不动了
            self.theme_seg.addItem(
                routeKey=key, text=text, onClick=lambda *_, k=key: self._on_theme(k)
            )
        group.add_row("主题", self.theme_seg, "浅色 / 深色 / 跟随系统实时切换")

        self.color_btn = ColorPickerButton(QColor(self.config.get("themeColor", "#3D7EFF")), "", group.panel)
        self.color_btn.setFixedSize(112, 28)
        self.color_btn.colorChanged.connect(self._on_color)
        group.add_row("主题色", self.color_btn, "按钮、选中态等强调色")

        opacity_row = QWidget(group.panel)
        opacity_layout = QHBoxLayout(opacity_row)
        opacity_layout.setContentsMargins(0, 0, 0, 0)
        opacity_layout.setSpacing(10)
        self.opacity_slider = Slider(Qt.Horizontal, opacity_row)
        self.opacity_slider.setFixedWidth(170)
        self.opacity_slider.setRange(20, 95)
        self.opacity_slider.valueChanged.connect(self._on_card_opacity)
        self.opacity_value = CaptionLabel("62%", opacity_row)
        self.opacity_value.setFixedWidth(38)
        opacity_layout.addWidget(self.opacity_slider)
        opacity_layout.addWidget(self.opacity_value)
        group.add_row("卡片不透明度", opacity_row, "调低更能透出背景")

        return group

    # ---- 背景 ----

    def _build_background(self) -> SettingsGroup:
        group = SettingsGroup("背景", self.window, self)

        self.bg_seg = SegmentedWidget(group.panel)
        self.bg_seg.setFixedWidth(270)
        for key, text in (("color", "渐变"), ("image", "图片"), ("video", "视频")):
            self.bg_seg.addItem(
                routeKey=key, text=text, onClick=lambda *_, k=key: self._on_bg_mode(k)
            )
        group.add_row("背景类型", self.bg_seg, "图片或视频均可，只影响本机显示")

        pick_row = QWidget(group.panel)
        pick_layout = QHBoxLayout(pick_row)
        pick_layout.setContentsMargins(0, 0, 0, 0)
        pick_layout.setSpacing(8)

        self.bg_name = CaptionLabel("未选择文件", pick_row)
        self.bg_name.setFixedWidth(190)
        self.bg_name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.bg_name.setTextColor(*MUTED_TEXT)

        self.pick_btn = PushButton(FluentIcon.FOLDER_ADD, "选择文件", pick_row)
        self.pick_btn.clicked.connect(self._pick_background)

        self.clear_btn = PushButton("清除", pick_row)
        self.clear_btn.setFixedWidth(64)
        self.clear_btn.clicked.connect(self._clear_background)

        pick_layout.addWidget(self.bg_name)
        pick_layout.addWidget(self.pick_btn)
        pick_layout.addWidget(self.clear_btn)
        group.add_row("背景文件", pick_row, "图片支持 jpg/png/webp，视频支持 mp4/mkv/webm 等")

        dim_row = QWidget(group.panel)
        dim_layout = QHBoxLayout(dim_row)
        dim_layout.setContentsMargins(0, 0, 0, 0)
        dim_layout.setSpacing(10)
        self.dim_slider = Slider(Qt.Horizontal, dim_row)
        self.dim_slider.setFixedWidth(170)
        self.dim_slider.setRange(0, 90)
        self.dim_slider.valueChanged.connect(self._on_dim)
        self.dim_value = CaptionLabel("40%", dim_row)
        self.dim_value.setFixedWidth(38)
        dim_layout.addWidget(self.dim_slider)
        dim_layout.addWidget(self.dim_value)
        group.add_row("遮罩强度", dim_row, "压暗背景，保证卡片上的文字看得清")

        blur_row = QWidget(group.panel)
        blur_layout = QHBoxLayout(blur_row)
        blur_layout.setContentsMargins(0, 0, 0, 0)
        blur_layout.setSpacing(10)
        self.blur_slider = Slider(Qt.Horizontal, blur_row)
        self.blur_slider.setFixedWidth(170)
        self.blur_slider.setRange(0, 48)
        self.blur_slider.valueChanged.connect(self._on_blur)
        self.blur_value = CaptionLabel("0", blur_row)
        self.blur_value.setFixedWidth(38)
        blur_layout.addWidget(self.blur_slider)
        blur_layout.addWidget(self.blur_value)
        group.add_row("图片模糊", blur_row, "只对图片背景生效，数值越大越虚化")

        self.loop_switch = SwitchButton(group.panel)
        self.loop_switch.setOnText("开")
        self.loop_switch.setOffText("关")
        self.loop_switch.checkedChanged.connect(self._on_loop)
        group.add_row("循环播放", self.loop_switch, "只对视频背景生效，背景视频始终静音")

        return group

    # ---- 数据 ----

    def _build_data(self) -> SettingsGroup:
        group = SettingsGroup("数据", self.window, self)

        self.data_path = CaptionLabel(str(ROOT / "data.json"), group.panel)
        self.data_path.setTextColor(*MUTED_TEXT)
        self.data_path.setWordWrap(True)
        group.add_row("数据文件", self.data_path, "纯 JSON，可直接备份或用 Git 管理")

        self.stats_label = BodyLabel("", group.panel)
        group.add_row("当前内容", self.stats_label, "统计会随条目增删自动更新")

        action_row = QWidget(group.panel)
        action_layout = QHBoxLayout(action_row)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(8)

        open_btn = PushButton(FluentIcon.FOLDER, "打开数据目录", action_row)
        open_btn.clicked.connect(self._open_data_dir)
        import_btn = PushButton(FluentIcon.DOWNLOAD, "导入浏览器书签", action_row)
        import_btn.clicked.connect(self._import_bookmarks)
        action_layout.addWidget(open_btn)
        action_layout.addWidget(import_btn)
        group.add_row("操作", action_row, "书签从 Chrome / Edge 的书签管理器导出为 HTML")

        return group

    # ---------- 取值 ----------

    def _load_values(self) -> None:
        self.theme_seg.setCurrentItem(self.config.get("theme", "dark"))
        self.color_btn.setColor(QColor(self.config.get("themeColor", "#3D7EFF")))

        opacity = int(float(self.config.get("cardOpacity", 0.62)) * 100)
        self.opacity_slider.setValue(opacity)
        self.opacity_value.setText(f"{opacity}%")

        bg = self.config.background
        self.bg_seg.setCurrentItem(bg.get("mode", "color"))
        self.bg_name.setText(self._short_name(bg.get("source", "")))

        dim = int(float(bg.get("dim", 0.4)) * 100)
        self.dim_slider.setValue(dim)
        self.dim_value.setText(f"{dim}%")

        blur = int(bg.get("blur", 0) or 0)
        self.blur_slider.setValue(blur)
        self.blur_value.setText(str(blur))

        self.loop_switch.setChecked(bool(bg.get("loop", True)))
        self._sync_loop_enabled()

        self.refresh_stats()

    def refresh_stats(self) -> None:
        stats = self.window.store.stats()
        self.stats_label.setText(
            f"{stats['total']} 条 · 工具 {stats['tools']} · 资料 {stats['links']} "
            f"· 收藏 {stats['favorite']} · 标签 {stats['tags']}"
        )

    @staticmethod
    def _short_name(source: str) -> str:
        if not source:
            return "未选择文件"
        name = Path(source).name
        return name if len(name) <= 22 else name[:19] + "…"

    # ---------- 回调 ----------

    def _on_theme(self, mode: str) -> None:
        if self._loading:
            return
        self.window.set_theme_mode(mode)

    def _on_color(self, color: QColor) -> None:
        if self._loading:
            return
        self.config.set("themeColor", color.name(), save=False)
        self._save_timer.start()
        self.window.apply_theme_color(color)

    def _on_card_opacity(self, value: int) -> None:
        self.opacity_value.setText(f"{value}%")
        if self._loading:
            return
        self.config.set("cardOpacity", value / 100.0, save=False)
        self._save_timer.start()
        self.window.apply_card_theme()

    def _on_bg_mode(self, mode: str) -> None:
        if self._loading:
            return

        source = self.config.background.get("source", "")
        suffix = Path(source).suffix.lower() if source else ""
        mismatched = (mode == "image" and suffix not in IMAGE_SUFFIXES) or (
            mode == "video" and suffix not in VIDEO_SUFFIXES
        )

        if mode != "color" and (not source or mismatched):
            # 还没有可用的文件，先记下模式再去挑文件；用户取消就回滚，
            # 别留下 mode 和 source 对不上的脏配置
            previous = self.config.background.get("mode", "color")
            self.config.set_background(mode=mode)
            self._sync_loop_enabled()
            if not self._pick_background():
                self.config.set_background(mode=previous)
                self.bg_seg.setCurrentItem(previous)
                self._sync_loop_enabled()
            return

        self.config.set_background(mode=mode)
        self._sync_loop_enabled()
        self.window.apply_background()

    def _pick_background(self) -> bool:
        """让用户挑一个背景文件。返回是否真的选中了（取消则为 False）。"""
        mode = self.config.background.get("mode", "color")
        if mode == "video":
            pattern = "视频 (*.mp4 *.mkv *.mov *.avi *.webm *.wmv *.m4v *.flv)"
        else:
            pattern = "图片 (*.jpg *.jpeg *.png *.bmp *.webp *.gif *.jfif)"

        path, _ = QFileDialog.getOpenFileName(
            self, "选择背景文件", str(BACKGROUNDS_DIR), pattern
        )
        if not path:
            return False

        suffix = Path(path).suffix.lower()
        if suffix in VIDEO_SUFFIXES:
            mode = "video"
        elif suffix in IMAGE_SUFFIXES:
            mode = "image"
        else:
            self._toast("只支持图片或视频文件作为背景", warning=True)
            return False

        self._save_timer.stop()
        self.config.set_background(mode=mode, source=path)
        self.bg_name.setText(self._short_name(path))
        self.bg_seg.setCurrentItem(mode)
        self._sync_loop_enabled()
        self.window.apply_background()
        self._toast("背景已更新")
        return True

    def _clear_background(self) -> None:
        self.config.set_background(mode="color", source="")
        self.bg_name.setText("未选择文件")
        self.bg_seg.setCurrentItem("color")
        self._sync_loop_enabled()
        self.window.apply_background()
        self._toast("已恢复内置渐变背景")

    def _on_dim(self, value: int) -> None:
        self.dim_value.setText(f"{value}%")
        if self._loading:
            return
        self.config.set_background(save=False, dim=value / 100.0)
        self._save_timer.start()
        # 只重画遮罩，不重新解码/模糊背景图片（BackgroundManager 按签名缓存）
        self.window.apply_background()

    def _on_blur(self, value: int) -> None:
        self.blur_value.setText(str(value))
        if self._loading:
            return
        self.config.set_background(save=False, blur=value)
        self._save_timer.start()
        self._blur_timer.start()

    def _on_loop(self, checked: bool) -> None:
        if self._loading:
            return
        self.config.set_background(save=False, loop=checked)
        self._save_timer.start()
        # 只改播放器循环开关，不重新加载视频
        self.window.set_background_loop(checked)

    def _sync_loop_enabled(self) -> None:
        self.loop_switch.setEnabled(self.config.background.get("mode") == "video")

    def _open_data_dir(self) -> None:
        import os

        try:
            os.startfile(str(ROOT))  # noqa: S606
        except OSError as exc:
            self._toast(f"打不开数据目录：{exc}", warning=True)

    def _import_bookmarks(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择浏览器导出的书签文件", str(Path.home()), "HTML 书签 (*.html *.htm)"
        )
        if not path:
            return
        try:
            items = import_bookmarks(path)
        except Exception as exc:
            self._toast(f"解析失败：{exc}", warning=True)
            return

        if not items:
            self._toast("没解析到任何书签", warning=True)
            return

        existing = {i.url for i in self.window.store.items if i.url}
        fresh = [i for i in items if i.url not in existing]
        skipped = len(items) - len(fresh)

        if not fresh:
            self._toast(f"这 {len(items)} 条书签都已经在库里了", warning=True)
            return

        self.window.store.add_many(fresh)
        # 书签文件夹会变成新分组，导航栏得先同步
        self.window.refresh_groups()
        self.window.refresh_all()
        self.refresh_stats()

        message = f"导入 {len(fresh)} 条书签"
        if skipped:
            message += f"，跳过 {skipped} 条重复"
        self._toast(message)

    def _toast(self, message: str, warning: bool = False) -> None:
        factory = InfoBar.warning if warning else InfoBar.success
        factory(
            title="",
            content=message,
            orient=Qt.Horizontal,
            isClosable=True,
            position=InfoBarPosition.BOTTOM_RIGHT,
            duration=2600,
            parent=self.window,
        )

    # ---------- 主题 ----------

    def apply_theme(self) -> None:
        dark = self.window.is_dark
        opacity = float(self.config.get("cardOpacity", 0.62))
        for group in self.findChildren(SettingsGroup):
            group.apply_theme(dark, opacity)

    def showEvent(self, event):
        super().showEvent(event)
        # 主题可能在别处被改过，每次显示时对齐一次
        self._loading = True
        self.theme_seg.setCurrentItem(self.window.config.get("theme", "dark"))
        self.color_btn.setColor(QColor(self.window.config.get("themeColor", "#3D7EFF")))
        self._loading = False
        self.refresh_stats()
