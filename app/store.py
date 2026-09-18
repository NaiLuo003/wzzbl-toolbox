# coding: utf-8
"""数据层：条目（本地工具 / Web 资料）的增删改查，落地为 data.json。"""
from __future__ import annotations

import json
import os
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from . import app_root

ROOT = app_root()
DATA_FILE = ROOT / "data.json"

# 条目类型 -> 中文标签
TYPES: dict[str, str] = {
    "tool": "工具",
    "poc": "POC",
    "link": "资料",
    "doc": "文档",
}

# 哪些类型归入「工具」页 / 「资料」页
TOOL_TYPES = ("tool", "poc")
LINK_TYPES = ("link", "doc")


@dataclass
class Item:
    """一条记录：既可以是本地可执行的东西，也可以是一个网址。"""

    name: str = ""
    type: str = "tool"
    category: str = ""
    tags: list[str] = field(default_factory=list)
    desc: str = ""
    url: str = ""
    path: str = ""
    cmd: str = ""
    args: str = ""             # 已废弃，并进 cmd 了；留着只为读得懂老数据
    cwd: str = ""              # 工作目录；留空则按 path 推断
    terminal: bool = False     # 在 cmd 窗口里跑，便于看输出、能交互
    icon: str = ""
    favorite: bool = False
    added: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self):
        if not self.added:
            self.added = date.today().isoformat()
        if isinstance(self.tags, str):
            self.tags = [t for t in (s.strip() for s in self.tags.split(",")) if t]

    @property
    def type_label(self) -> str:
        return TYPES.get(self.type, self.type)

    @property
    def is_local(self) -> bool:
        """是否有本地实体（决定卡片上是否显示「启动」）。"""
        return bool(self.path or self.cmd)

    @property
    def subtitle(self) -> str:
        parts = [self.type_label]
        if self.category:
            parts.append(self.category)
        return " · ".join(parts)

    def haystack(self) -> str:
        """全文搜索用的小写文本。"""
        return " ".join(
            [self.name, self.desc, self.category, self.url, self.path, self.cmd, *self.tags]
        ).lower()

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Item":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


class Store:
    """data.json 的读写与查询。每次变更立即落盘，不引入数据库。

    分组就是条目的 category，但单独存一份列表，这样空分组也能留着。
    """

    def __init__(self, path: Path = DATA_FILE):
        self.path = path
        self.items: list[Item] = []
        self.groups: list[str] = []
        self.load()

    # ---------- 持久化 ----------

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items, self.groups = [], []
            return

        if isinstance(raw, dict):
            records = raw.get("items", [])
            self.groups = [g for g in raw.get("groups", []) if isinstance(g, str)]
        else:
            records = raw
            self.groups = []

        self.items = [Item.from_dict(d) for d in records if isinstance(d, dict)]
        self._sync_groups()

    def _sync_groups(self) -> None:
        """把条目里出现过、但列表里没有的分类补进来。

        手改过 data.json、或从旧版本升上来的数据都能自动补齐，不会丢分组。
        """
        known = set(self.groups)
        for item in self.items:
            if item.category and item.category not in known:
                self.groups.append(item.category)
                known.add(item.category)

    def save(self) -> None:
        self._sync_groups()  # 新增条目带来的新分类要跟着进分组列表
        payload = {
            "version": 2,
            "groups": self.groups,
            "items": [i.to_dict() for i in self.items],
        }
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, self.path)

    # ---------- 分组 ----------

    def add_group(self, name: str) -> bool:
        """新建分组。重名或空名返回 False。"""
        name = (name or "").strip()
        if not name or name in self.groups:
            return False
        self.groups.append(name)
        self.save()
        return True

    def rename_group(self, old: str, new: str) -> bool:
        new = (new or "").strip()
        if not new or new == old or old not in self.groups or new in self.groups:
            return False
        self.groups[self.groups.index(old)] = new
        for item in self.items:
            if item.category == old:
                item.category = new
        self.save()
        return True

    def remove_group(self, name: str, delete_items: bool = False) -> int:
        """删除分组，返回受影响的条目数。

        delete_items=True 时连同组内条目一起删掉，否则只是把条目移出分组。
        """
        if name not in self.groups:
            return 0
        affected = [i for i in self.items if i.category == name]
        if delete_items:
            self.items = [i for i in self.items if i.category != name]
        else:
            for item in affected:
                item.category = ""
        self.groups.remove(name)
        self.save()
        return len(affected)

    def count_in_group(self, name: str) -> int:
        return sum(1 for i in self.items if i.category == name)

    # ---------- 增删改 ----------

    def add(self, item: Item) -> Item:
        self.items.append(item)
        self.save()
        return item

    def update(self, item: Item) -> None:
        for idx, existing in enumerate(self.items):
            if existing.id == item.id:
                self.items[idx] = item
                self.save()
                return

    def delete(self, item_id: str) -> None:
        before = len(self.items)
        self.items = [i for i in self.items if i.id != item_id]
        if len(self.items) != before:
            self.save()

    def delete_many(self, ids: Iterable[str]) -> int:
        ids = set(ids)
        before = len(self.items)
        self.items = [i for i in self.items if i.id not in ids]
        removed = before - len(self.items)
        if removed:
            self.save()
        return removed

    def get(self, item_id: str) -> Optional[Item]:
        return next((i for i in self.items if i.id == item_id), None)

    def toggle_favorite(self, item_id: str) -> bool:
        item = self.get(item_id)
        if item is None:
            return False
        item.favorite = not item.favorite
        self.save()
        return item.favorite

    def add_many(self, items: Iterable[Item]) -> int:
        items = list(items)
        if not items:
            return 0
        self.items.extend(items)
        self.save()
        return len(items)

    # ---------- 查询 ----------

    def query(
        self,
        keyword: str = "",
        types: Optional[Iterable[str]] = None,
        tag: str = "",
        category: str = "",
        favorite: bool = False,
        sort: str = "added",
    ) -> list[Item]:
        result = self.items

        if types:
            allowed = set(types)
            result = [i for i in result if i.type in allowed]
        if tag:
            result = [i for i in result if tag in i.tags]
        if category:
            result = [i for i in result if i.category == category]
        if favorite:
            result = [i for i in result if i.favorite]

        keyword = keyword.strip().lower()
        if keyword:
            words = keyword.split()
            result = [i for i in result if all(w in i.haystack() for w in words)]

        if sort == "name":
            result = sorted(result, key=lambda i: i.name.lower())
        elif sort == "type":
            result = sorted(result, key=lambda i: (i.type, i.name.lower()))
        else:  # added：先按日期倒序，稳定排序把收藏顶到前面
            result = sorted(result, key=lambda i: i.added, reverse=True)
            result = sorted(result, key=lambda i: not i.favorite)

        return result

    def tags(self, types: Optional[Iterable[str]] = None) -> list[tuple[str, int]]:
        counter: Counter[str] = Counter()
        for item in self.items:
            if types and item.type not in set(types):
                continue
            counter.update(item.tags)
        return counter.most_common()

    def categories(self, types: Optional[Iterable[str]] = None) -> list[tuple[str, int]]:
        counter: Counter[str] = Counter()
        for item in self.items:
            if types and item.type not in set(types):
                continue
            if item.category:
                counter[item.category] += 1
        return counter.most_common()

    def stats(self) -> dict:
        return {
            "total": len(self.items),
            "tools": sum(1 for i in self.items if i.type in TOOL_TYPES),
            "links": sum(1 for i in self.items if i.type in LINK_TYPES),
            "favorite": sum(1 for i in self.items if i.favorite),
            "tags": len({t for i in self.items for t in i.tags}),
        }
