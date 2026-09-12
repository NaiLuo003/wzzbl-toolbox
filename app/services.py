# coding: utf-8
"""对外动作：抓网页元数据、启动本地工具、导入浏览器书签。"""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from html.parser import HTMLParser
from pathlib import Path

from .store import Item

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
FETCH_TIMEOUT = 8
MAX_HTML_BYTES = 512 * 1024
MAX_BOOKMARK_BYTES = 32 * 1024 * 1024

# 只允许这两种协议。放开的话 file:// 会读本机文件、并把内容写进条目描述，
# 从别处导入一份 data.json 就足以让人读到本机任意可读文件。
ALLOWED_SCHEMES = ("http", "https")


def _scheme_of(url: str) -> str:
    return urllib.parse.urlsplit(url).scheme.lower()


def _is_web_url(url: str) -> bool:
    return _scheme_of(url) in ALLOWED_SCHEMES


def _encode_url(url: str) -> str:
    """转义路径和查询里的非 ASCII 字符，中文链接才打得开。

    已经编码过的 %xx 要原样保留，所以 safe 里带上 %。
    """
    parts = urllib.parse.urlsplit(url)
    if not parts.netloc:
        return url
    try:
        return urllib.parse.urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~"),
                urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=?~"),
                urllib.parse.quote(parts.fragment, safe="/%:@!$&'()*+,;=?~"),
            )
        )
    except (TypeError, ValueError):
        return url


def _child_env() -> dict:
    """让启动的子进程也用 UTF-8。

    Windows 默认走 GBK，脚本里 print 中文、读写中文路径都会乱码甚至报错。
    这两个变量对非 Python 程序无害。
    """
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


# ---------------------------------------------------------------- 网页元数据


class _MetaParser(HTMLParser):
    """从 <head> 里捞出 title / description / og:title / og:image。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: dict[str, str] = {}
        self._in_title = False
        self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            data = {k.lower(): (v or "") for k, v in attrs}
            key = (data.get("property") or data.get("name") or "").lower()
            if key and data.get("content"):
                self.meta.setdefault(key, data["content"])
        elif tag == "body":
            self._done = True  # head 结束，不必再解析

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "head":
            self._done = True

    def handle_data(self, data):
        if self._in_title and not self.title:
            self.title = data.strip()


def normalize_url(url: str) -> str:
    """补全 scheme，去掉首尾空白。"""
    url = (url or "").strip()
    if not url:
        return ""
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "http://" + url
    return url


def fetch_metadata(url: str) -> dict:
    """抓取标题 / 描述 / 站点图标。失败时抛异常，由调用方兜底。"""
    url = normalize_url(url)
    if not url:
        raise ValueError("URL 为空")
    if not _is_web_url(url):
        raise ValueError("只支持 http / https 链接")

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
        final_url = response.geturl()
        if not _is_web_url(final_url):  # 挡住重定向到 file:// 之类
            raise ValueError("重定向到了非 http(s) 地址")
        charset = response.headers.get_content_charset()
        raw = response.read(MAX_HTML_BYTES)

    text = raw.decode(charset or "utf-8", errors="ignore")

    parser = _MetaParser()
    try:
        parser.feed(text)
    except Exception:
        pass

    parts = urllib.parse.urlsplit(final_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    favicon = parser.meta.get("icon") or ""
    if not favicon:
        favicon = urllib.parse.urljoin(final_url, "/favicon.ico")

    title = (
        parser.meta.get("og:title")
        or parser.title
        or parser.meta.get("twitter:title")
        or parts.netloc
    )
    desc = (
        parser.meta.get("description")
        or parser.meta.get("og:description")
        or parser.meta.get("twitter:description")
        or ""
    )

    return {
        "title": html.unescape(title).strip()[:200],
        "desc": html.unescape(desc).strip()[:400],
        "icon": favicon,
        "origin": origin,
        "url": final_url,
    }


# ---------------------------------------------------------------- 启动 / 打开

# 用哪个解释器跑哪些脚本
_SCRIPT_RUNNERS = {
    ".py": lambda p: [sys.executable, p],
    ".pyw": lambda p: [sys.executable, p],
    ".js": lambda p: ["node", p],
    ".bat": lambda p: [p],
    ".cmd": lambda p: [p],
    ".ps1": lambda p: ["powershell", "-ExecutionPolicy", "Bypass", "-File", p],
    ".sh": lambda p: ["bash", p],
}


def resolve_placeholders(text: str, target: str) -> str:
    return text.replace("{target}", target or "").replace("{python}", sys.executable)


def launch_item(item: Item, target: str = "") -> tuple[bool, str]:
    """按 命令 > 本地路径 > 网址 的优先级启动，返回 (是否成功, 说明)。"""
    cwd = None

    if item.cmd.strip():
        command = resolve_placeholders(item.cmd.strip(), target)
        if item.path:
            p = Path(item.path)
            cwd = str(p if p.is_dir() else p.parent)
        try:
            subprocess.Popen(
                command, shell=True, cwd=cwd or None, env=_child_env()
            )
            return True, f"已执行：{command}"
        except OSError as exc:
            return False, f"执行失败：{exc}"

    if item.path.strip():
        try:
            path = Path(resolve_placeholders(item.path.strip(), target))
            exists = path.exists()
        except (OSError, ValueError) as exc:
            return False, f"路径无效：{exc}"

        if not exists:
            return False, f"路径不存在：{path}"

        if path.is_dir():
            os.startfile(str(path))  # noqa: S606 - 本地可信路径
            return True, f"已打开目录：{path}"

        runner = _SCRIPT_RUNNERS.get(path.suffix.lower())
        try:
            if runner:
                subprocess.Popen(
                    runner(str(path)), cwd=str(path.parent), env=_child_env()
                )
            else:
                os.startfile(str(path))  # noqa: S606 - exe / 文档交给系统
            return True, f"已启动：{path.name}"
        except OSError as exc:
            return False, f"启动失败：{exc}"

    if item.url.strip():
        return open_url(item.url, target)

    return False, "这条记录既没有路径也没有网址"


def open_url(url: str, target: str = "") -> tuple[bool, str]:
    url = resolve_placeholders(normalize_url(url), target)
    if not url:
        return False, "网址为空"
    if not _is_web_url(url):
        return False, "只支持 http / https 链接"
    webbrowser.open(_encode_url(url))
    return True, f"已在浏览器打开：{url}"


def reveal_in_explorer(item: Item) -> tuple[bool, str]:
    """在资源管理器中定位本地实体。"""
    if not item.path:
        return False, "这条记录没有本地路径"
    try:
        path = Path(item.path)
        exists = path.exists()
    except (OSError, ValueError) as exc:
        return False, f"路径无效：{exc}"
    if not exists:
        return False, f"路径不存在：{path}"
    if path.is_dir():
        os.startfile(str(path))  # noqa: S606 - 本地可信路径
    else:
        subprocess.Popen(
            ["explorer", "/select,", str(path)], env=_child_env()
        )
    return True, "已在资源管理器中定位"


def copy_to_clipboard(text: str) -> None:
    from PySide6.QtGui import QGuiApplication

    QGuiApplication.clipboard().setText(text)


# ---------------------------------------------------------------- 书签导入


class _BookmarkParser(HTMLParser):
    """解析 Chrome / Edge 导出的 bookmarks.html，保留文件夹层级作为分类。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.entries: list[tuple[str, str, str]] = []  # (标题, 网址, 分类)
        self._folders: list[str] = []
        self._pending: str | None = None
        self._in_h3 = False

    def handle_starttag(self, tag, attrs):
        data = {k.lower(): (v or "") for k, v in attrs}
        if tag == "h3":
            self._in_h3 = True
        elif tag == "a" and data.get("href"):
            self._pending = data["href"]

    def handle_endtag(self, tag):
        if tag == "h3":
            self._in_h3 = False
        elif tag == "a":
            self._pending = None
        elif tag == "dl":
            if self._folders:
                self._folders.pop()

    def handle_data(self, data):
        text = data.strip()
        if not text:
            return
        if self._in_h3:
            self._folders.append(text)
            return
        if self._pending:
            folder = self._folders[-1] if self._folders else ""
            self.entries.append((text, self._pending, folder))
            self._pending = None


def import_bookmarks(html_path: str) -> list[Item]:
    """读取浏览器导出的书签 HTML，返回待入库的条目。"""
    path = Path(html_path)
    try:
        if path.stat().st_size > MAX_BOOKMARK_BYTES:
            raise ValueError("书签文件超过 32 MB，可能选错了文件")
    except OSError as exc:
        raise ValueError(f"读不到这个文件：{exc}") from exc

    text = path.read_text(encoding="utf-8", errors="ignore")
    parser = _BookmarkParser()
    parser.feed(text)

    items: list[Item] = []
    seen: set[str] = set()
    for title, url, folder in parser.entries:
        if not url.lower().startswith(("http://", "https://")):
            continue
        if url in seen:
            continue
        seen.add(url)
        items.append(
            Item(
                name=title.strip()[:200] or url,
                type="link",
                category=folder.strip() or "书签导入",
                url=url,
                desc="",
            )
        )
    return items
