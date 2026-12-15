# coding: utf-8
"""主窗口：FluentWindow + 自绘背景层。"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPixmap
from qfluentwidgets import (
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    NavigationItemPosition,
    FluentWindow,
    RoundMenu,
    Theme,
    isDarkTheme,
    qconfig,
    setTheme,
    setThemeColor,
)
from PySide6.QtWidgets import QApplication

from .. import APP_TITLE, app_root
from ..config import Config
from ..store import Store
from .background import BackgroundLayer, BackgroundManager
from .dialogs import DeleteGroupDialog, TextInputDialog
from .pages.library import LibraryPage
from .pages.settings import SettingsPage

THEME_MAP = {"light": Theme.LIGHT, "dark": Theme.DARK, "auto": Theme.AUTO}

# 各页面的导航元数据：(属性名, 类型标识, 标题, 图标)
PAGE_SPECS = [
    ("home_page", "all", "全部", FluentIcon.HOME),
    ("tools_page", "tools", "工具", FluentIcon.DEVELOPER_TOOLS),
    ("links_page", "links", "资料", FluentIcon.LINK),
    ("favorite_page", "favorite", "收藏", FluentIcon.HEART),
]

GROUP_ICON = FluentIcon.TAG
NEW_GROUP_KEY = "__new_group__"
GROUP_ROUTE_PREFIX = "group:"


def group_route(name: str) -> str:
    return f"{GROUP_ROUTE_PREFIX}{name}"


def _menu_action(text: str, parent, slot) -> QAction:
    """菜单项。triggered 带一个 bool，用 *_ 吃掉，别让它顶掉闭包里的值。"""
    action = QAction(text, parent)
    action.triggered.connect(lambda *_: slot())
    return action


APP_ICON_REL = "ico/icon.ico"


def make_app_icon() -> QIcon:
    """窗口与任务栏图标。

    优先用 ico/icon.ico——打包后它在 exe 旁边（app_root() 指向那里），
    源码运行时在项目根目录。读不到就退回现画的渐变方块。
    """
    custom = app_root() / APP_ICON_REL
    if custom.is_file():
        icon = QIcon(str(custom))
        if not icon.isNull():
            return icon
    return _drawn_icon()


def _drawn_icon() -> QIcon:
    """没有图标文件时现画一个，省得界面上一片空白。"""
    size = 128
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor("#4C8DFF"))
    gradient.setColorAt(1.0, QColor("#8E5BFF"))
    painter.setBrush(gradient)
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(6, 6, size - 12, size - 12, 30, 30)

    painter.setPen(QColor(255, 255, 255, 245))
    font = painter.font()
    font.setPointSize(52)
    font.setWeight(font.Weight.DemiBold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "工")
    painter.end()

    return QIcon(pixmap)


class MainWindow(FluentWindow):
    def __init__(self, store: Store, config: Config, parent=None):
        super().__init__(parent)
        self.store = store
        self.config = config
        self._last_bg_error = ""

        size = config.get("window", {})
        width = int(size.get("width", 1340))
        height = int(size.get("height", 880))
        # 窗口尺寸不能超过当前屏幕可用区域：1080p@125% 时逻辑高度只有 816，
        # 默认的 880 会把窗口底部顶到任务栏下面
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(width, max(900, available.width() - 20))
            height = min(height, max(600, available.height() - 20))
        self.resize(width, height)
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(make_app_icon())

        # 背景交给我们自己画，关掉系统的 Mica
        self.setMicaEffectEnabled(False)
        self.setCustomBackgroundColor(QColor(0, 0, 0, 0), QColor(0, 0, 0, 0))

        self.bg_manager = BackgroundManager(config, self)
        self.bg_layer = BackgroundLayer(self.bg_manager, self)
        self.bg_layer.is_dark = self.is_dark

        self._build_pages()

        qconfig.themeChangedFinished.connect(self._on_theme_changed)

    # ---------- 页面 ----------

    def _build_pages(self) -> None:
        self.library_pages: list[LibraryPage] = []
        self.pages: dict[str, object] = {}
        self.group_pages: dict[str, LibraryPage] = {}
        self._group_names: dict[str, str] = {}

        for attr, kind, title, icon in PAGE_SPECS:
            page = LibraryPage(self, kind=kind, parent=self)
            page.setObjectName(f"{kind}Page")
            setattr(self, attr, page)
            self.pages[kind] = page
            self.library_pages.append(page)
            self.addSubInterface(page, icon, title, isTransparent=True)

        self.navigationInterface.addItemHeader("分组")
        self.refresh_groups()

        self.settings_page = SettingsPage(self, parent=self)
        self.settings_page.setObjectName("settingsPage")
        self.pages["settings"] = self.settings_page
        self.addSubInterface(
            self.settings_page,
            FluentIcon.SETTING,
            "设置",
            position=NavigationItemPosition.BOTTOM,
            isTransparent=True,
        )

        self.stackedWidget.currentChanged.connect(lambda _: self._sync_background())

        # qfluentwidgets 默认以收起状态启动导航栏，分组名和页面名全看不见。
        # 窗口够宽时先展开；窗口窄于阈值时 panel 的 resize 事件仍会自动收起。
        panel = getattr(self.navigationInterface, "panel", None)
        if panel is not None:
            panel.expand(False)

    # ---------- 分组 ----------

    def _all_library_pages(self):
        yield from self.library_pages
        yield from self.group_pages.values()

    def refresh_groups(self, select_group: str = "") -> None:
        """按最新的分组列表同步导航栏分组区。

        分组没变时（绝大多数增删改）直接跳过；分组改名/新增/删除时才重建
        导航项，并复用仍然存在的分组页面，保留它们的筛选和卡片池。
        """
        new_groups = list(self.store.groups)
        current_names = [self._group_names.get(route, "") for route in self.group_pages]
        if getattr(self, "_groups_ready", False) and current_names == new_groups:
            return

        current = self.stackedWidget.currentWidget()
        keep_page = (
            current
            if isinstance(current, LibraryPage) and current.kind == "group"
            else None
        )

        old_by_name = {
            self._group_names[route]: page
            for route, page in self.group_pages.items()
            if route in self._group_names
        }
        keep_names = set(new_groups)

        for route, page in list(self.group_pages.items()):
            name = self._group_names.get(route, "")
            self.group_pages.pop(route)
            self.removeInterface(page, isDelete=name not in keep_names)
        self.navigationInterface.removeWidget(NEW_GROUP_KEY)
        self._group_names.clear()

        for name in new_groups:
            route = group_route(name)
            page = old_by_name.get(name)
            if page is None:
                page = LibraryPage(self, kind="group", group=name, parent=self)
            else:
                page.group = name
                page.title_label.setText(name)
            page.setObjectName(route)
            self.group_pages[route] = page
            self._group_names[route] = name
            self.addSubInterface(page, GROUP_ICON, name, isTransparent=True)
            self._attach_group_menu(route)

        self.navigationInterface.addItem(
            routeKey=NEW_GROUP_KEY,
            icon=FluentIcon.ADD,
            text="新建分组",
            onClick=self._create_group,
        )
        self._groups_ready = True

        switched = False
        if keep_page is not None:
            for route, page in self.group_pages.items():
                if page is keep_page:
                    self.switchTo(page)
                    self.navigationInterface.setCurrentItem(route)
                    switched = True
                    break
        if not switched and select_group:
            route = group_route(select_group)
            page = self.group_pages.get(route)
            if page is not None:
                self.switchTo(page)
                self.navigationInterface.setCurrentItem(route)

    def _attach_group_menu(self, route: str) -> None:
        widget = self.navigationInterface.widget(route)
        if widget is None:
            return
        widget.setContextMenuPolicy(Qt.CustomContextMenu)
        # 信号带一个 QPoint，显式接在第一个参数上，别用默认参数去接
        widget.customContextMenuRequested.connect(
            lambda pos, r=route: self._show_group_menu(r, pos)
        )

    def _show_group_menu(self, route: str, pos) -> None:
        name = self._group_names.get(route)
        widget = self.navigationInterface.widget(route)
        if not name or widget is None:
            return

        menu = RoundMenu(parent=self)
        menu.addAction(_menu_action("重命名分组", menu, lambda: self._rename_group(name)))
        menu.addSeparator()
        menu.addAction(_menu_action("删除分组", menu, lambda: self._delete_group(name)))
        menu.exec(widget.mapToGlobal(pos))

    def _create_group(self) -> None:
        dialog = TextInputDialog(
            self,
            title="新建分组",
            hint="分组就是条目的分类，可以随时重命名或删除。",
            placeholder="例如 扫描器、内网、待整理",
            ok_text="创建",
        )
        if not dialog.exec():
            return

        name = dialog.value()
        if not self.store.add_group(name):
            self._notify(f"「{name}」已经存在了", warning=True)
            return
        self.refresh_groups()
        self._notify(f"已创建分组「{name}」，右键分组名可重命名或删除")

    def _rename_group(self, old: str) -> None:
        dialog = TextInputDialog(
            self,
            title="重命名分组",
            hint=f"把「{old}」改成：",
            initial=old,
            ok_text="保存",
        )
        if not dialog.exec():
            return

        new = dialog.value()
        if new == old:
            return
        if not self.store.rename_group(old, new):
            self._notify("改名失败：名称为空或已存在", warning=True)
            return
        self.refresh_groups(select_group=new)
        self.refresh_all()
        self._notify(f"「{old}」已重命名为「{new}」")

    def _delete_group(self, name: str) -> None:
        count = self.store.count_in_group(name)
        dialog = DeleteGroupDialog(name, count, self)
        if not dialog.exec():
            return

        purge = dialog.delete_items()
        current = self.stackedWidget.currentWidget()
        on_this_group = (
            isinstance(current, LibraryPage)
            and current.kind == "group"
            and current.group == name
        )
        if on_this_group:
            self.switchTo(self.home_page)
            self.navigationInterface.setCurrentItem("allPage")

        removed = self.store.remove_group(name, delete_items=purge)
        self.refresh_groups()
        self.refresh_all()

        if purge and removed:
            self._notify(f"已删除分组「{name}」及其 {removed} 个条目")
        elif removed:
            self._notify(f"已删除分组「{name}」，{removed} 个条目已移出分组")
        else:
            self._notify(f"已删除分组「{name}」")

    def _notify(self, message: str, warning: bool = False) -> None:
        factory = InfoBar.warning if warning else InfoBar.success
        factory(
            title="",
            content=message,
            orient=Qt.Horizontal,
            isClosable=True,
            position=InfoBarPosition.BOTTOM_RIGHT,
            duration=2600,
            parent=self,
        )

    # ---------- 背景 ----------

    @property
    def is_dark(self) -> bool:
        return isDarkTheme()

    def apply_background(self) -> None:
        self.bg_layer.is_dark = self.is_dark
        # 按物理像素传目标尺寸：125% / 150% DPI 缩放下图片才不会被放大糊掉
        dpr = self.devicePixelRatioF()
        target = QSize(
            int(round(self.width() * dpr)),
            int(round(self.height() * dpr)),
        )
        self.bg_manager.apply(target)
        self.bg_layer.update()
        error = self.bg_manager.error
        if error and error != self._last_bg_error and self.isVisible():
            self._notify(error, warning=True)
        self._last_bg_error = error

    def set_background_loop(self, loop: bool) -> None:
        """只改视频循环开关，别重新加载整个背景。"""
        self.bg_manager.set_loop(loop)

    def _sync_background(self) -> None:
        """切页时把背景层压回最底；当前页有脏数据就刷新一次。"""
        self.bg_layer.lower()
        page = self.stackedWidget.currentWidget()
        if isinstance(page, LibraryPage) and page.is_dirty:
            page.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # resize() 在 __init__ 早期就会被触发，那时背景层还没建好
        layer = getattr(self, "bg_layer", None)
        if layer is not None:
            layer.setGeometry(self.rect())
            layer.lower()

    # ---------- 主题 ----------

    def set_theme_mode(self, mode: str) -> None:
        if mode not in THEME_MAP:  # 挡住脏值，别写进配置
            mode = "dark"
        self.config.set("theme", mode)
        setTheme(THEME_MAP[mode])

    def apply_theme_color(self, color: QColor) -> None:
        setThemeColor(color)

    def apply_card_theme(self) -> None:
        current = self.stackedWidget.currentWidget()
        for page in self._all_library_pages():
            if page is current or page.isVisible():
                page.apply_theme()
            else:
                page.mark_theme_dirty()
        self.settings_page.apply_theme()

    def _on_theme_changed(self) -> None:
        dark = self.is_dark
        self.bg_layer.is_dark = dark
        self.bg_layer.update()
        self._apply_navigation_tint(dark)
        self.apply_card_theme()

    def _apply_navigation_tint(self, dark: bool) -> None:
        """让导航面板透出背景。

        不要给面板 setStyleSheet —— 那会顶掉父级传下来的整套 NavigationPanel
        规则（含尺寸与圆角），面板会画出一块残缺的底色。关掉 WA_StyledBackground
        只是不再绘制样式表里的背景色，其余规则仍然生效。
        """
        interface = getattr(self, "navigationInterface", None)
        if interface is None:
            return
        try:
            interface.setAcrylicEnabled(False)
        except AttributeError:
            pass

        panel = getattr(interface, "panel", None)
        if panel is not None:
            panel.setAttribute(Qt.WA_StyledBackground, False)

    # ---------- 数据刷新 ----------

    def refresh_all(self) -> None:
        """数据整体变化后：当前页立刻重建，其他页打脏标记，切过去时再刷新。"""
        current = self.stackedWidget.currentWidget()
        for page in self._all_library_pages():
            if page is current:
                page.refresh()
            else:
                page.invalidate()
        self.settings_page.refresh_stats()

    def refresh_counts(self) -> None:
        """条目的收藏状态变化后，让其他页面在下次显示时跟上。"""
        current = self.stackedWidget.currentWidget()
        for page in self._all_library_pages():
            if page is not current:
                page.invalidate()
        self.settings_page.refresh_stats()

    # ---------- 生命周期 ----------

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_background()
        self._apply_navigation_tint(self.is_dark)

    def closeEvent(self, event):
        size = self.config.get("window", {})
        size.update({"width": self.width(), "height": self.height()})
        self.config.set("window", size)
        self.bg_manager.stop()
        super().closeEvent(event)


def create_window(store: Store, config: Config) -> MainWindow:
    """在创建窗口前先把主题定下来，避免首帧闪一下。"""
    mode = config.get("theme", "dark")
    setTheme(THEME_MAP.get(mode, Theme.DARK))
    setThemeColor(QColor(config.get("themeColor", "#3D7EFF")))

    return MainWindow(store, config)
