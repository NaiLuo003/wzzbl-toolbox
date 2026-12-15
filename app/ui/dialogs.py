# coding: utf-8
"""对话框：新增 / 编辑条目，以及通用确认框。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    EditableComboBox,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBoxBase,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    SubtitleLabel,
    ToolButton,
)

from ..services import default_command, fetch_metadata, normalize_url
from ..store import TYPES, Item
from .card import MUTED_TEXT


class _FetchThread(QThread):
    """后台抓网页元数据，避免卡住界面。"""

    done = Signal(dict)
    fail = Signal(str)

    def __init__(self, url: str, parent=None):
        super().__init__(parent)
        self.url = url

    def run(self):
        try:
            self.done.emit(fetch_metadata(self.url))
        except Exception as exc:  # 网络问题一律反馈给界面
            self.fail.emit(str(exc))


# 抓取线程不挂在对话框下面：用户点了「抓取」马上关掉对话框时，父对象析构
# 会连带销毁仍在运行的 QThread，Qt 直接 abort。这里保活到线程自己跑完。
_LIVE_THREADS: set[_FetchThread] = set()


class ItemDialog(MessageBoxBase):
    """新增或编辑一条记录。item 为 None 时是新增。"""

    def __init__(
        self,
        parent=None,
        item: Item | None = None,
        categories=(),
        tags=(),
        default_category: str = "",
    ):
        super().__init__(parent)
        self.item = item
        self.default_category = default_category
        self.result: Item | None = None
        self._thread: _FetchThread | None = None

        self.titleLabel = SubtitleLabel("编辑条目" if item else "新增条目", self)
        self.viewLayout.addWidget(self.titleLabel)
        self.viewLayout.addSpacing(4)

        self._build_form(categories, tags)
        self._fill(item)

        self.yesButton.setText("保存")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(560)

    # ---------- 表单 ----------

    def _build_form(self, categories, tags) -> None:
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 0)

        def label(text: str) -> BodyLabel:
            lab = BodyLabel(text, self)
            lab.setFixedWidth(52)
            lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return lab

        row = 0

        self.name_edit = LineEdit(self)
        self.name_edit.setPlaceholderText("必填，例如 Nuclei")
        self.name_edit.setClearButtonEnabled(True)
        grid.addWidget(label("名称"), row, 0)
        grid.addWidget(self.name_edit, row, 1, 1, 2)
        row += 1

        self.type_combo = EditableComboBox(self)
        for key, text in TYPES.items():
            self.type_combo.addItem(text, userData=key)
        self.type_combo.setCurrentIndex(0)

        self.category_combo = EditableComboBox(self)
        self.category_combo.setPlaceholderText("分类，例如 扫描器")
        for name, _count in categories:
            self.category_combo.addItem(name)
        self.category_combo.setCurrentIndex(-1)

        type_row = QHBoxLayout()
        type_row.setSpacing(10)
        type_row.addWidget(self.type_combo, 1)
        type_row.addWidget(self.category_combo, 1)
        grid.addWidget(label("类型"), row, 0)
        grid.addLayout(type_row, row, 1, 1, 2)
        row += 1

        self.tags_edit = LineEdit(self)
        self.tags_edit.setPlaceholderText("逗号分隔，例如 扫描, 模板")
        self.tags_edit.setClearButtonEnabled(True)
        grid.addWidget(label("标签"), row, 0)
        grid.addWidget(self.tags_edit, row, 1, 1, 2)
        row += 1

        self.url_edit = LineEdit(self)
        self.url_edit.setPlaceholderText("https://…  填了可点右侧抓取标题")
        self.url_edit.setClearButtonEnabled(True)
        self.fetch_btn = PushButton("抓取", self)
        self.fetch_btn.setFixedWidth(70)
        self.fetch_btn.clicked.connect(self._on_fetch)
        grid.addWidget(label("网址"), row, 0)
        grid.addWidget(self.url_edit, row, 1)
        grid.addWidget(self.fetch_btn, row, 2)
        row += 1

        self.path_edit = LineEdit(self)
        self.path_edit.setPlaceholderText("本地 exe / 脚本 / 文件夹 的完整路径")
        self.path_edit.setClearButtonEnabled(True)
        self.path_btn = PushButton("浏览", self)
        self.path_btn.setFixedWidth(70)
        self.path_btn.clicked.connect(self._pick_path)
        grid.addWidget(label("路径"), row, 0)
        grid.addWidget(self.path_edit, row, 1)
        grid.addWidget(self.path_btn, row, 2)
        row += 1

        self.cmd_edit = LineEdit(self)
        # 占位文字别写太长：QLineEdit 会按它算自然宽度，把整个对话框撑开
        self.cmd_edit.setPlaceholderText("留空 = 按路径自动识别")
        self.cmd_edit.setClearButtonEnabled(True)
        grid.addWidget(label("命令"), row, 0)
        grid.addWidget(self.cmd_edit, row, 1, 1, 2)
        row += 1

        self.cwd_edit = LineEdit(self)
        # 占位文字别写太长：QLineEdit 会按它算自然宽度，把整个对话框撑开
        self.cwd_edit.setPlaceholderText("留空则用「路径」所在目录")
        self.cwd_edit.setClearButtonEnabled(True)
        self.cwd_btn = PushButton("浏览", self)
        self.cwd_btn.setFixedWidth(70)
        self.cwd_btn.clicked.connect(self._pick_cwd)
        grid.addWidget(label("工作目录"), row, 0)
        grid.addWidget(self.cwd_edit, row, 1)
        grid.addWidget(self.cwd_btn, row, 2)
        row += 1

        self.terminal_check = CheckBox("在 cmd 窗口中运行", self)
        grid.addWidget(self.terminal_check, row, 1, 1, 2)
        row += 1

        self.desc_edit = LineEdit(self)
        self.desc_edit.setPlaceholderText("一句话说明")
        self.desc_edit.setClearButtonEnabled(True)
        grid.addWidget(label("描述"), row, 0)
        grid.addWidget(self.desc_edit, row, 1, 1, 2)
        row += 1

        self.fav_check = CheckBox("加入收藏", self)
        grid.addWidget(self.fav_check, row, 1, 1, 2)
        row += 1

        self.viewLayout.addLayout(grid)

        hint = CaptionLabel(
            "提示：启动优先级是「命令 → 路径 → 网址」。命令留空时会按路径自动识别"
            "解释器（python / node / java -jar 等），要带参数就一并写在命令里。"
            "跑脚本时勾选「在 cmd 窗口中运行」才看得到输出。",
            self,
        )
        hint.setTextColor(*MUTED_TEXT)
        hint.setWordWrap(True)  # 不换行的话这段文字会把对话框撑宽
        self.viewLayout.addWidget(hint)

    def _fill(self, item: Item | None) -> None:
        if item is None:
            # 在某个分组页里点新增，就默认归到那个分组
            if self.default_category:
                self.category_combo.setText(self.default_category)
            return
        self.name_edit.setText(item.name)
        index = self.type_combo.findData(item.type)
        if index >= 0:
            self.type_combo.setCurrentIndex(index)
        else:
            self.type_combo.setText(item.type)
        self.category_combo.setText(item.category)
        self.tags_edit.setText(", ".join(item.tags))
        self.url_edit.setText(item.url)
        self.path_edit.setText(item.path)
        self.cmd_edit.setText(self._effective_command(item))
        self.cwd_edit.setText(item.cwd)
        self.terminal_check.setChecked(item.terminal)
        self.desc_edit.setText(item.desc)
        self.fav_check.setChecked(item.favorite)

    @staticmethod
    def _effective_command(item: Item) -> str:
        """算出该显示在「命令」里的内容。

        「参数」字段已经去掉了（它和「命令」功能重合，只是命令的后缀），
        但老条目里可能还存着值。直接在界面上无视它，会让显示的命令和实际
        执行的对不上，所以这里并进去，让用户看到真正会跑的东西。
        """
        cmd = item.cmd.strip()
        extra = item.args.strip()
        if not extra:
            return cmd
        if not cmd:
            # 命令原本留空，靠自动识别解释器；光有参数拼不出完整命令，
            # 先把识别结果固化下来
            cmd = default_command(item.path)
        return f"{cmd} {extra}".strip()

    # ---------- 交互 ----------

    def _pick_path(self) -> None:
        """先问清楚要选文件还是文件夹，再弹一次对话框。

        之前是「文件对话框取消后自动再弹文件夹对话框」，用户取消一次反而被
        追着弹第二个框，很烦。
        """
        start = self.path_edit.text().strip()
        if start:
            candidate = Path(start)
            start = str(candidate if candidate.is_dir() else candidate.parent)
            if not Path(start).is_dir():
                start = ""
        start = start or str(Path.home())

        menu = RoundMenu(parent=self)
        menu.addAction(self._make_action("选择文件", menu, lambda: self._pick_file(start)))
        menu.addAction(self._make_action("选择文件夹", menu, lambda: self._pick_folder(start)))
        menu.exec(self.path_btn.mapToGlobal(self.path_btn.rect().bottomLeft()))

    @staticmethod
    def _make_action(text: str, parent, slot) -> QAction:
        action = QAction(text, parent)
        action.triggered.connect(lambda *_: slot())
        return action

    def _pick_file(self, start: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件（可执行文件 / 脚本）", start, "所有文件 (*)"
        )
        if path:
            self.path_edit.setText(str(Path(path)))

    def _pick_folder(self, start: str) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹", start)
        if folder:
            self.path_edit.setText(str(Path(folder)))

    def _pick_cwd(self) -> None:
        start = self.cwd_edit.text().strip()
        if not start or not Path(start).is_dir():
            start = str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择工作目录", start)
        if folder:
            self.cwd_edit.setText(str(Path(folder)))

    def _on_fetch(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self._toast("先填写网址", warning=True)
            return
        if self._thread is not None and self._thread.isRunning():
            return

        self.fetch_btn.setEnabled(False)
        self.fetch_btn.setText("抓取中")

        thread = _FetchThread(url)
        _LIVE_THREADS.add(thread)
        thread.done.connect(self._on_fetch_done)
        thread.fail.connect(self._on_fetch_fail)
        thread.finished.connect(self._reset_fetch_button)

        def _cleanup(t=thread):
            _LIVE_THREADS.discard(t)
            t.deleteLater()

        thread.finished.connect(_cleanup)
        self._thread = thread
        thread.start()

    def _detach_thread(self) -> None:
        """对话框关闭时断开信号，线程在后台自己跑完再回收。"""
        thread = self._thread
        self._thread = None
        if thread is None:
            return
        for signal, slot in (
            (thread.done, self._on_fetch_done),
            (thread.fail, self._on_fetch_fail),
            (thread.finished, self._reset_fetch_button),
        ):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def done(self, result: int) -> None:
        self._detach_thread()
        super().done(result)

    def _reset_fetch_button(self) -> None:
        self.fetch_btn.setEnabled(True)
        self.fetch_btn.setText("抓取")

    def _on_fetch_done(self, meta: dict) -> None:
        if not self.name_edit.text().strip():
            self.name_edit.setText(meta.get("title", ""))
        if not self.desc_edit.text().strip():
            self.desc_edit.setText(meta.get("desc", ""))
        if not self.url_edit.text().strip():
            self.url_edit.setText(meta.get("url", ""))
        if not self.category_combo.text().strip() and meta.get("origin"):
            self.category_combo.setText(meta["origin"])
        self._toast("已抓取标题与描述")

    def _on_fetch_fail(self, message: str) -> None:
        self._toast(f"抓取失败：{message}", warning=True)

    def _toast(self, message: str, warning: bool = False) -> None:
        factory = InfoBar.warning if warning else InfoBar.success
        factory(
            title="",
            content=message,
            orient=Qt.Horizontal,
            isClosable=True,
            position=InfoBarPosition.TOP,
            duration=2600 if warning else 2200,
            parent=self,
        )

    # ---------- 校验 / 取值 ----------

    def validate(self) -> bool:
        name = self.name_edit.text().strip()
        url = self.url_edit.text().strip()
        path = self.path_edit.text().strip()

        if not name and not url and not path:
            self._toast("名称、网址、路径至少要填一个", warning=True)
            return False

        if not name:
            self.name_edit.setText(url or Path(path).name or path)

        self._collect()
        return True

    def _collect(self) -> None:
        tags = [t.strip() for t in self.tags_edit.text().replace("，", ",").split(",")]
        type_key = self.type_combo.currentData()
        if type_key is None:  # 用户手动输入了别的类型
            text = self.type_combo.text().strip()
            type_key = next((k for k, v in TYPES.items() if v == text), "tool")

        data = dict(
            name=self.name_edit.text().strip(),
            type=type_key,
            category=self.category_combo.text().strip(),
            tags=[t for t in tags if t],
            desc=self.desc_edit.text().strip(),
            url=normalize_url(self.url_edit.text()) if self.url_edit.text().strip() else "",
            path=self.path_edit.text().strip(),
            cmd=self.cmd_edit.text().strip(),
            args="",  # 字段已从界面去掉；老值在 _fill 时并进了命令
            cwd=self.cwd_edit.text().strip(),
            terminal=self.terminal_check.isChecked(),
            favorite=self.fav_check.isChecked(),
        )

        if self.item is None:
            self.result = Item(**data)
        else:
            for key, value in data.items():
                setattr(self.item, key, value)
            self.result = self.item


class TextInputDialog(MessageBoxBase):
    """一个带说明文字的单行输入框。新建分组、填写目标都走它。"""

    def __init__(
        self,
        parent=None,
        *,
        title: str = "输入",
        hint: str = "",
        placeholder: str = "",
        initial: str = "",
        ok_text: str = "确定",
    ):
        super().__init__(parent)
        self.titleLabel = SubtitleLabel(title, self)
        self.viewLayout.addWidget(self.titleLabel)

        if hint:
            label = CaptionLabel(hint, self)
            label.setTextColor(*MUTED_TEXT)
            label.setWordWrap(True)
            self.viewLayout.addWidget(label)

        self.edit = LineEdit(self)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        self.edit.setText(initial)
        self.edit.returnPressed.connect(self._on_return)
        self.viewLayout.addWidget(self.edit)

        self.yesButton.setText(ok_text)
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(440)
        self.edit.setFocus()
        self.edit.selectAll()

    def _on_return(self) -> None:
        if self.validate():
            self.accept()

    def validate(self) -> bool:
        if not self.edit.text().strip():
            InfoBar.warning(
                title="",
                content="不能为空",
                orient=Qt.Horizontal,
                isClosable=True,
                position=InfoBarPosition.TOP,
                duration=2000,
                parent=self,
            )
            return False
        return True

    def value(self) -> str:
        return self.edit.text().strip()


class TargetDialog(TextInputDialog):
    """命令或网址里含 {target} 时，运行前问一下要填什么。"""

    def __init__(self, item: Item, parent=None):
        super().__init__(
            parent,
            title="填写目标",
            hint=f"「{item.name}」里有 {{target}} 占位符，填好后点运行。",
            placeholder="例如 https://example.com 或 192.168.1.10",
            ok_text="运行",
        )


class DeleteGroupDialog(MessageBoxBase):
    """删除分组前确认，并让用户决定组内条目怎么办。"""

    def __init__(self, name: str, count: int, parent=None):
        super().__init__(parent)
        self.count = count
        self.check: CheckBox | None = None

        self.titleLabel = SubtitleLabel("删除分组", self)
        self.viewLayout.addWidget(self.titleLabel)

        hint = CaptionLabel(f"确定要删除分组「{name}」吗？", self)
        hint.setTextColor(*MUTED_TEXT)
        hint.setWordWrap(True)
        self.viewLayout.addWidget(hint)

        if count:
            note = CaptionLabel(
                f"组内有 {count} 个条目。不勾选的话，它们会移出分组但保留下来。", self
            )
            note.setTextColor(*MUTED_TEXT)
            note.setWordWrap(True)
            self.viewLayout.addWidget(note)

            self.check = CheckBox(f"连同这 {count} 个条目一起删除", self)
            self.viewLayout.addWidget(self.check)

        self.yesButton.setText("删除")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(460)

    def delete_items(self) -> bool:
        return bool(self.check is not None and self.check.isChecked())
