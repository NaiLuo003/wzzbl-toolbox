# coding: utf-8
"""主窗口：FluentWindow + 自绘背景层。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication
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

from .. import APP_NAME, app_root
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

        size = config.get("window", {})
        self.resize(int(size.get("width", 1340)), int(size.get("height", 880)))
        self.setWindowTitle(APP_NAME)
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

    # ---------- 分组 ----------

    def _all_library_pages(self):
        yield from self.library_pages
        yield from self.group_pages.values()

    def refresh_groups(self) -> None:
        """按最新的分组列表整块重建导航栏分组区。

        分组会随条目的分类增删而变化（import/新增/改名都可能引入新分组），
        整块重建比增量维护可靠得多。
        """
        current = self.stackedWidget.currentWidget()
        keep = ""
        if isinstance(current, LibraryPage) and current.kind == "group":
            keep = current.objectName()

        for route, page in list(self.group_pages.items()):
            self.group_pages.pop(route)
            self.removeInterface(page, isDelete=True)
        self.navigationInterface.removeWidget(NEW_GROUP_KEY)
        self._group_names.clear()

        for name in self.store.groups:
            route = group_route(name)
            page = LibraryPage(self, kind="group", group=name, parent=self)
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

        if keep and keep in self.group_pages:
            self.switchTo(self.group_pages[keep])
            self.navigationInterface.setCurrentItem(keep)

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
        self.refresh_groups()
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
        self.bg_manager.apply(self.size())
        self.bg_layer.update()

    def _sync_background(self) -> None:
        """切页时把背景层压回最底，顺便让当前页刷新一次。"""
        self.bg_layer.lower()
        page = self.stackedWidget.currentWidget()
        if isinstance(page, LibraryPage):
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
        for page in self.library_pages:
            page.apply_theme()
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
        for page in self._all_library_pages():
            page.refresh()
        self.settings_page.refresh_stats()

    def refresh_counts(self) -> None:
        """条目的收藏 / 增删变化后，让其他页面跟上。"""
        current = self.stackedWidget.currentWidget()
        for page in self._all_library_pages():
            if page is not current:
                page.refresh()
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

    for widget in QApplication.topLevelWidgets():
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    return MainWindow(store, config)
