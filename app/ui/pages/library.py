# coding: utf-8
"""卡片墙页面：一个页面类支撑「全部 / 工具 / 资料 / 收藏」四种视图。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    FlowLayout,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    RoundMenu,
    SearchLineEdit,
    SmoothScrollArea,
    TitleLabel,
)

from ...services import copy_to_clipboard, launch_item, reveal_in_explorer
from ...store import LINK_TYPES, TOOL_TYPES, Item
from ..card import MUTED_TEXT, ItemCard
from ..dialogs import ItemDialog, TargetDialog

KIND_TITLES = {
    "all": "全部",
    "tools": "工具",
    "links": "资料",
    "favorite": "收藏",
}

KIND_HINTS = {
    "all": "所有工具与资料都在这里",
    "tools": "本地工具与 PoC 脚本",
    "links": "网页资料与文档",
    "favorite": "你标记过的重点条目",
}

SORT_OPTIONS = [("最近添加", "added"), ("按名称", "name"), ("按类型", "type")]


class LibraryPage(QWidget):
    """卡片墙。所有筛选都在内存里做，数据量几千条无压力。

    kind="group" 时只看 group 指定的那个分组，此时分类下拉没有意义，会隐藏。

    性能：页面首次显示 / 数据变更后才重建卡片；卡片按 id 复用，切页和搜索
    只调整布局，不会把几百张卡片反复销毁重建。
    """

    countChanged = Signal()

    def __init__(self, window, kind: str = "all", group: str = "", parent=None):
        super().__init__(parent)
        self.window = window
        self.kind = kind
        self.group = group
        self.store = window.store
        self.config = window.config

        self._keyword = ""
        self._category = ""
        self._tag = ""
        self._sort = "added"
        self._cards: list[ItemCard] = []
        self._card_pool: dict[str, ItemCard] = {}
        self._dirty = True
        self._theme_dirty = False
        self._filter_sig = None

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(220)
        self._debounce.timeout.connect(self._refresh_if_visible)

        self._build()
        self.apply_theme()

    # ---------- 构建 ----------

    def _title(self) -> str:
        if self.kind == "group":
            return self.group
        return KIND_TITLES.get(self.kind, "全部")

    def _hint(self) -> str:
        if self.kind == "group":
            return "这个分组里的条目"
        return KIND_HINTS.get(self.kind, "")

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget(self)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(30, 22, 30, 10)
        header_layout.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.title_label = TitleLabel(self._title(), header)
        self.hint_label = CaptionLabel(self._hint(), header)
        self.hint_label.setTextColor(*MUTED_TEXT)
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.hint_label)
        title_row.addLayout(title_col, 1)

        self.count_label = BodyLabel("", header)
        self.count_label.setTextColor(*MUTED_TEXT)
        title_row.addWidget(self.count_label, 0, Qt.AlignBottom)

        self.add_btn = PrimaryPushButton(FluentIcon.ADD, "新增", header)
        self.add_btn.clicked.connect(self.add_item)
        title_row.addWidget(self.add_btn, 0, Qt.AlignBottom)

        header_layout.addLayout(title_row)

        # 工具栏
        tools = QHBoxLayout()
        tools.setSpacing(10)

        self.search = SearchLineEdit(header)
        self.search.setPlaceholderText("搜索名称、描述、标签、网址…")
        self.search.setFixedWidth(320)
        self.search.textChanged.connect(self._on_search)
        tools.addWidget(self.search)

        self.category_combo = ComboBox(header)
        self.category_combo.setFixedWidth(140)
        self.category_combo.currentIndexChanged.connect(self._on_category)
        tools.addWidget(self.category_combo)
        # 分组页已经限定了分类，再放下拉只会让人以为筛选失灵
        self.category_combo.setVisible(self.kind != "group")

        self.tag_combo = ComboBox(header)
        self.tag_combo.setFixedWidth(130)
        self.tag_combo.currentIndexChanged.connect(self._on_tag)
        tools.addWidget(self.tag_combo)

        self.sort_combo = ComboBox(header)
        for text, _key in SORT_OPTIONS:
            self.sort_combo.addItem(text)
        self.sort_combo.setFixedWidth(120)
        self.sort_combo.currentIndexChanged.connect(self._on_sort)
        tools.addWidget(self.sort_combo)

        tools.addStretch(1)
        header_layout.addSpacing(6)
        header_layout.addLayout(tools)

        root.addWidget(header)

        # 卡片区
        self.scroll = SmoothScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(SmoothScrollArea.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background: transparent; border: none;}")
        self.scroll.viewport().setStyleSheet("background: transparent;")

        self.container = QWidget()
        self.container.setStyleSheet("background: transparent;")
        self.flow = FlowLayout(self.container, needAni=False, isTight=False)
        self.flow.setContentsMargins(30, 6, 30, 30)
        self.flow.setHorizontalSpacing(16)
        self.flow.setVerticalSpacing(16)
        self.container.setLayout(self.flow)
        self.scroll.setWidget(self.container)

        root.addWidget(self.scroll, 1)

        # 空状态
        self.empty = QLabel("这里还什么都没有\n点右上角「新增」加一条，或到设置里导入浏览器书签", self)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color: rgba(160,170,190,190); background: transparent;")
        self.empty.hide()
        root.addWidget(self.empty, 1)

        self.setStyleSheet("LibraryPage{background: transparent;}")

    # ---------- 显示 / 脏标记 ----------

    def invalidate(self) -> None:
        """数据变了但页面还没显示，等切过来再重建。"""
        self._dirty = True

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def showEvent(self, event):
        super().showEvent(event)
        if self._theme_dirty:
            self.apply_theme()
        if self._dirty:
            self.refresh()

    def _refresh_if_visible(self) -> None:
        if self.isVisible():
            self.refresh()
        else:
            self._dirty = True

    # ---------- 筛选回调 ----------

    def _on_search(self, text: str) -> None:
        self._keyword = text
        self._debounce.start()

    def _on_category(self, index: int) -> None:
        self._category = self.category_combo.itemData(index) or ""
        self.refresh()

    def _on_tag(self, index: int) -> None:
        self._tag = self.tag_combo.itemData(index) or ""
        self.refresh()

    def _on_sort(self, index: int) -> None:
        if 0 <= index < len(SORT_OPTIONS):
            self._sort = SORT_OPTIONS[index][1]
            self.refresh()

    def _types(self) -> tuple[str, ...] | None:
        if self.kind == "tools":
            return TOOL_TYPES
        if self.kind == "links":
            return LINK_TYPES
        return None

    # ---------- 刷新 ----------

    def refresh(self) -> None:
        types = self._types()
        categories = self.store.categories(types)
        tags = self.store.tags(types)

        # 当前选中的分类/标签被删掉了，下拉会回到「全部」，
        # 查询条件也得同步清掉，否则界面显示全部、结果却是空的
        category_names = {name for name, _ in categories}
        tag_names = {name for name, _ in tags}
        if self._category and self._category not in category_names:
            self._category = ""
        if self._tag and self._tag not in tag_names:
            self._tag = ""

        items = self.store.query(
            keyword=self._keyword,
            types=types,
            tag=self._tag,
            category=self.group or self._category,
            favorite=self.kind == "favorite",
            sort=self._sort,
        )

        self._rebuild_filters(categories, tags)
        self._render(items)
        self.count_label.setText(f"共 {len(items)} 项")
        self._dirty = False

    def _rebuild_filters(self, categories, tags) -> None:
        """分类 / 标签下拉随数据变化更新，同时保持当前选择。

        显示文本带计数，真正的筛选值放在 userData 里。选项没变就不重建，
        搜索时不会每敲一个字都把两个下拉清空重填一遍。
        """
        signature = (tuple(categories), tuple(tags))
        if signature == self._filter_sig:
            return
        self._filter_sig = signature

        for combo, current, source in (
            (self.category_combo, self._category, categories),
            (self.tag_combo, self._tag, tags),
        ):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("全部", userData="")
            selected = 0
            for idx, (name, count) in enumerate(source, start=1):
                combo.addItem(f"{name} ({count})", userData=name)
                if name == current:
                    selected = idx
            combo.setCurrentIndex(selected)
            combo.blockSignals(False)

    def _clear_cards(self) -> None:
        """彻底清空卡片区与卡片池。"""
        while self.flow.count():
            taken = self.flow.takeAt(0)
            if taken is None:
                continue
            widget = taken if isinstance(taken, QWidget) else taken.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._cards.clear()
        self._card_pool.clear()

    def _connect_card(self, card: ItemCard) -> None:
        card.activated.connect(self._on_activate)
        card.favorite_toggled.connect(self._on_favorite)
        card.edit_requested.connect(self.edit_item)
        card.delete_requested.connect(self.delete_item)
        card.reveal_requested.connect(self._on_reveal)
        card.copy_requested.connect(self._on_copy)
        card.menu_requested.connect(self._show_menu)

    def _render(self, items: list[Item]) -> None:
        """按结果调整卡片布局：已有的复用，新增的才创建，多余的隐藏留着下次用。"""
        dark = self.window.is_dark
        opacity = float(self.config.get("cardOpacity", 0.62))

        self.container.setUpdatesEnabled(False)
        try:
            # 条目被删除后，池里的旧卡片也释放掉
            live_ids = {i.id for i in self.store.items}
            for item_id in [k for k in self._card_pool if k not in live_ids]:
                card = self._card_pool.pop(item_id)
                card.hide()
                card.deleteLater()

            new_cards: list[ItemCard] = []
            for item in items:
                card = self._card_pool.get(item.id)
                if card is None:
                    card = ItemCard(
                        item, dark=dark, card_opacity=opacity, parent=self.container
                    )
                    self._connect_card(card)
                    self._card_pool[item.id] = card
                else:
                    card.update_item(item)
                new_cards.append(card)

            new_ids = {id(card) for card in new_cards}

            # 先把卡片从布局里摘下来（不销毁），不在新结果里的隐藏进池子
            while self.flow.count():
                taken = self.flow.takeAt(0)
                if taken is None:
                    continue
                widget = taken if isinstance(taken, QWidget) else taken.widget()
                if widget is not None and id(widget) not in new_ids:
                    widget.hide()

            self._cards = new_cards
            for card in new_cards:
                self.flow.addWidget(card)
                if not card.isVisible():
                    card.show()
        finally:
            self.container.setUpdatesEnabled(True)

        has_items = bool(items)
        self.scroll.setVisible(has_items)
        self.empty.setVisible(not has_items)
        if not has_items:
            self.empty.setText(
                "没有匹配的条目\n换个关键词，或把筛选条件调回「全部」"
                if self._keyword or self._category or self._tag
                else "这里还什么都没有\n点右上角「新增」加一条，或到设置里导入浏览器书签"
            )

    def _show_menu(self, item: Item, global_pos) -> None:
        self.build_menu(item).exec(global_pos)

    # ---------- 卡片操作 ----------

    def _on_activate(self, item: Item) -> None:
        target = ""
        fields = (item.cmd, item.url, item.path, item.args, item.cwd)
        if any("{target}" in (text or "") for text in fields):
            dialog = TargetDialog(item, self.window)
            if not dialog.exec():
                return
            target = dialog.value()

        ok, message = launch_item(item, target)
        self._notify(message, ok)

    def _on_favorite(self, item: Item) -> None:
        self.store.toggle_favorite(item.id)
        if self.kind == "favorite":
            self.refresh()
        else:
            card = self._card_pool.get(item.id)
            if card is not None:
                card.refresh_favorite()
        self.window.refresh_counts()
        self.countChanged.emit()

    def _on_reveal(self, item: Item) -> None:
        ok, message = reveal_in_explorer(item)
        self._notify(message, ok)

    def _on_copy(self, item: Item) -> None:
        text = item.cmd or item.url or item.path
        if not text:
            self._notify("这条记录没有可复制的内容", False)
            return
        copy_to_clipboard(text)
        self._notify("已复制到剪贴板", True)

    def _notify(self, message: str, ok: bool) -> None:
        factory = InfoBar.success if ok else InfoBar.warning
        factory(
            title="",
            content=message,
            orient=Qt.Horizontal,
            isClosable=True,
            position=InfoBarPosition.BOTTOM_RIGHT,
            duration=2400,
            parent=self.window,
        )

    # ---------- 增删改 ----------

    def _group_options(self) -> list[tuple[str, int]]:
        """分类下拉的选项：分组列表 + 各自条目数（含空分组）。"""
        return [(g, self.store.count_in_group(g)) for g in self.store.groups]

    def add_item(self) -> None:
        dialog = ItemDialog(
            self.window,
            item=None,
            categories=self._group_options(),
            tags=[t for t, _ in self.store.tags()],
            default_category=self.group,
        )
        if not dialog.exec() or dialog.result is None:
            return
        self.store.add(dialog.result)
        self.window.refresh_groups()  # 可能引入了新分组，导航栏要跟上
        self.window.refresh_all()
        self._notify(f"已添加：{dialog.result.name}", True)

    def edit_item(self, item: Item) -> None:
        dialog = ItemDialog(
            self.window,
            item=item,
            categories=self._group_options(),
            tags=[t for t, _ in self.store.tags()],
        )
        if not dialog.exec() or dialog.result is None:
            return
        self.store.update(dialog.result)
        self.window.refresh_groups()
        self.window.refresh_all()
        self._notify(f"已保存：{dialog.result.name}", True)

    def delete_item(self, item: Item) -> None:
        from qfluentwidgets import MessageBox

        box = MessageBox("删除确认", f"确定要删除「{item.name}」吗？此操作不可撤销。", self.window)
        box.yesButton.setText("删除")
        box.cancelButton.setText("取消")
        if not box.exec():
            return
        self.store.delete(item.id)
        self.window.refresh_groups()
        self.window.refresh_all()
        self._notify(f"已删除：{item.name}", True)

    # ---------- 主题 ----------

    def apply_theme(self) -> None:
        dark = self.window.is_dark
        opacity = float(self.config.get("cardOpacity", 0.62))
        for card in self._card_pool.values():
            card.set_dark(dark, opacity)

        self.hint_label.setTextColor(*MUTED_TEXT)
        self.count_label.setTextColor(*MUTED_TEXT)
        self.empty.setStyleSheet(
            f"color: {'rgba(154,168,189,200)' if dark else 'rgba(84,97,122,200)'};"
            "background: transparent;"
        )
        self._theme_dirty = False

    def mark_theme_dirty(self) -> None:
        """隐藏页面先记下主题变化，切过来时再刷卡片，切换主题才不卡。"""
        self._theme_dirty = True

    # ---------- 右键菜单工厂（供卡片使用）---------

    def build_menu(self, item: Item) -> RoundMenu:
        menu = RoundMenu(parent=self.window)

        action = QAction("▶  启动" if item.is_local else "↗  打开", menu)
        action.triggered.connect(lambda *_: self._on_activate(item))
        menu.addAction(action)

        if item.is_local:
            action = QAction("在资源管理器中定位", menu)
            action.triggered.connect(lambda *_: self._on_reveal(item))
            menu.addAction(action)

        menu.addSeparator()

        action = QAction("编辑", menu)
        action.triggered.connect(lambda *_: self.edit_item(item))
        menu.addAction(action)

        action = QAction("复制命令 / 网址 / 路径", menu)
        action.triggered.connect(lambda *_: self._on_copy(item))
        menu.addAction(action)

        action = QAction("取消收藏" if item.favorite else "加入收藏", menu)
        action.triggered.connect(lambda *_: self._on_favorite(item))
        menu.addAction(action)

        menu.addSeparator()

        action = QAction("删除", menu)
        action.triggered.connect(lambda *_: self.delete_item(item))
        menu.addAction(action)

        return menu
