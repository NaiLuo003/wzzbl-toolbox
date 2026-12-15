# coding: utf-8
"""对外动作：抓网页元数据、启动本地工具、导入浏览器书签。"""
from __future__ import annotations

import codecs
import functools
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from html.parser import HTMLParser
from pathlib import Path

from . import IS_FROZEN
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
# 非终端启动时别弹黑框（Windows 上 cmd / 控制台程序会闪一下）
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CMD_SPECIAL = set("&|<>^()")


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
        elif tag == "link":
            data = {k.lower(): (v or "") for k, v in attrs}
            rel = data.get("rel", "").lower().split()
            href = data.get("href", "")
            if href and "icon" in rel:
                self.meta.setdefault("icon", href)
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

    text = _decode_html(raw, charset)

    parser = _MetaParser()
    try:
        parser.feed(text)
    except Exception:
        pass

    parts = urllib.parse.urlsplit(final_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    favicon = parser.meta.get("icon") or ""
    if favicon:
        favicon = urllib.parse.urljoin(final_url, favicon)
    else:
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
        "title": title.strip()[:200],
        "desc": desc.strip()[:400],
        "icon": favicon,
        "origin": origin,
        "url": final_url,
    }


def _decode_html(raw: bytes, header_charset: str | None) -> str:
    """解码 HTML。响应头没给 charset 时，从 <meta charset> 里猜一个。

    国内站点大量用 GBK / GB2312，只按 UTF-8 解会全是乱码。
    """
    charset = header_charset
    if not charset:
        match = re.search(
            rb"charset\s*=\s*[\"']?\s*([a-zA-Z0-9._-]+)", raw[:4096], re.I
        )
        if match:
            charset = match.group(1).decode("ascii", errors="ignore")
    if charset:
        normalized = charset.lower().replace("_", "-")
        if normalized in ("gb2312", "gbk"):
            charset = "gb18030"
        try:
            codecs.lookup(charset)
        except LookupError:
            charset = None
    return raw.decode(charset or "utf-8", errors="ignore")


# ---------------------------------------------------------------- 启动 / 打开

@functools.lru_cache(maxsize=1)
def _python_exe() -> str:
    """跑 .py 脚本用的解释器。

    优先用 PATH 里的 python —— 跟用户在 cmd 里敲 `python main.py` 是同一个，
    虚拟环境靠激活或者写全路径来指定。
    打包后 sys.executable 是工具箱自己，绝不能拿它跑脚本，所以只有源码运行时
    才允许退回当前解释器。
    """
    found = shutil.which("python") or shutil.which("python3")
    if found:
        return found
    return "python" if IS_FROZEN else sys.executable


def _find_bash() -> str | None:
    """找 bash。Windows 不自带，通常来自 Git for Windows。"""
    found = shutil.which("bash")
    if found:
        return found
    candidates = (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Git/bin/bash.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Git/bin/bash.exe",
    )
    return next((str(p) for p in candidates if p.is_file()), None)


# 需要解释器的脚本：扩展名 -> 解释器命令（脚本路径会接在后面）
_SCRIPT_PREFIXES = {
    ".js": ["node"],
    ".mjs": ["node"],
    ".cjs": ["node"],
    ".jar": ["java", "-jar"],
    ".rb": ["ruby"],
    ".pl": ["perl"],
    ".php": ["php"],
    ".lua": ["lua"],
    ".ps1": ["powershell", "-ExecutionPolicy", "Bypass", "-File"],
}

# 自己能跑、不用解释器的
_NATIVE = (".exe", ".com", ".scr", ".bat", ".cmd")


def _script_runner(path: Path) -> list[str] | None:
    """给这个文件配一条启动命令。

    返回 None 表示认不出该怎么跑，调用方要么交给系统按文件关联打开，
    要么提示用户直接写「命令」。
    .sh 在 Windows 上要借 Git Bash，找不到时抛 RuntimeError。
    """
    suffix = path.suffix.lower()

    if suffix in _NATIVE:
        return [str(path)]
    if suffix in (".py", ".pyw"):
        return [_python_exe(), str(path)]
    if suffix == ".sh":
        bash = _find_bash()
        if not bash:
            raise RuntimeError(
                "找不到 bash。跑 .sh 需要 Git for Windows 或 WSL，装好后重启本程序"
            )
        return [bash, str(path)]

    prefix = _SCRIPT_PREFIXES.get(suffix)
    if prefix:
        return [*prefix, str(path)]
    return None


def _resolve_cwd(item: Item, target: str = "") -> str | None:
    """工作目录：优先用条目里填的，否则用「路径」所在目录。

    脚本里的相对路径按它算，跑 crd.sh 这类脚本时不设对就会找不到文件。
    路径和工作目录里的占位符要先解析，否则拿带 {target} 的字符串算目录会算错。
    """
    cwd = resolve_placeholders(item.cwd.strip(), target).strip()
    if cwd:
        return cwd
    raw_path = resolve_placeholders(item.path.strip(), target).strip()
    if raw_path:
        p = Path(raw_path)
        return str(p if p.is_dir() else p.parent)
    return None


def _quote_token(token: str) -> str:
    """带空格或 cmd 元字符的路径塞进命令行时要加引号。"""
    if any(ch.isspace() or ch in _CMD_SPECIAL for ch in token):
        return f'"{token}"'
    return token


def _spawn_terminal(command: str, cwd: str | None) -> tuple[bool, str]:
    """开一个新的 cmd 窗口跑命令。

    用 /k 而不是 /c：跑完窗口留着，输出和报错不会一闪而过。

    整条命令行是当成**一个字符串**传给 Popen 的，不要改成参数列表——
    Python 拼列表时会把我们自己加的引号再转义一层，cmd 收到带字面引号的
    命令名，直接报「不是内部或外部命令」。
    """
    try:
        subprocess.Popen(
            f"cmd /k {command}",
            shell=False,
            cwd=cwd,
            env=_child_env(),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
        )
    except OSError as exc:
        return False, _describe_error(exc, "终端启动失败")
    return True, f"已在终端中启动：{command}"


def _compose(base: str, extra: str) -> str:
    """拼上附加参数。"""
    return f"{base} {extra}" if extra else base


def _describe_error(exc: OSError, fallback: str) -> str:
    """把 Windows 的错误码翻成人话。

    这两个在工具箱里很常见：1223 是用户点掉了权限/安全提示，740 是目标程序
    本身要求管理员权限——直接抛原始英文错误用户看不懂。
    """
    code = getattr(exc, "winerror", None) or exc.errno
    if code == 1223:
        return "启动被取消了——可能是否掉了权限或安全提示"
    if code == 740:
        return "这个程序需要管理员权限，得用管理员身份运行"
    return f"{fallback}：{exc}"


def _open_with_system(path: Path) -> str:
    """交给系统按文件关联打开（目录、.pdf、未知类型之类）。

    成功返回空串，失败返回给用户看的说明。

    os.startfile 并不是万无一失的：文件要是触发 UAC 提权或"安全警告"，
    用户点了取消，它会抛 WinError 1223。不接住的话整个程序就崩了。
    """
    try:
        os.startfile(str(path))  # noqa: S606 - 本地可信路径
    except OSError as exc:
        return _describe_error(exc, "打不开")
    return ""


def resolve_placeholders(text: str, target: str) -> str:
    # 没用到 {python} 就别去 PATH 里找解释器
    if "{python}" in text:
        text = text.replace("{python}", _python_exe())
    if "{target}" in text:
        text = text.replace("{target}", target or "")
    return text


def default_command(path: str) -> str:
    """按路径推断出的启动命令；推断不出就返回空串。

    界面上要把「参数」并进「命令」时用它：命令原本留空的话，光有参数拼不出
    完整命令（不知道解释器是什么），得先把自动识别的结果固化下来。
    """
    if not path.strip():
        return ""
    try:
        runner = _script_runner(Path(path.strip()))
    except RuntimeError:
        return ""
    return " ".join(_quote_token(t) for t in runner) if runner else ""


def launch_item(item: Item, target: str = "") -> tuple[bool, str]:
    """按 命令 > 本地路径 > 网址 的优先级启动，返回 (是否成功, 说明)。

    item.args 是已废弃的老字段，有值时会追加在命令后面（只为兼容老数据，
    界面上的「参数」框已经去掉了）；item.cwd 指定工作目录，
    item.terminal 决定要不要开 cmd 窗口——需要看输出或者要交互的必须开，
    否则用户什么都看不到。
    """
    cwd = _resolve_cwd(item, target)
    extra = resolve_placeholders(item.args.strip(), target)

    if item.cmd.strip():
        command = _compose(resolve_placeholders(item.cmd.strip(), target), extra)
        if item.terminal:
            return _spawn_terminal(command, cwd)
        try:
            subprocess.Popen(
                command,
                shell=True,
                cwd=cwd,
                env=_child_env(),
                creationflags=_NO_WINDOW,
            )
            return True, f"已执行：{command}"
        except OSError as exc:
            return False, _describe_error(exc, "执行失败")

    if item.path.strip():
        try:
            path = Path(resolve_placeholders(item.path.strip(), target))
            exists = path.exists()
        except (OSError, ValueError) as exc:
            return False, f"路径无效：{exc}"

        if not exists:
            return False, f"路径不存在：{path}"

        if path.is_dir():
            if item.terminal:
                return False, "目录没法在终端里跑，给它填一条「命令」再勾选终端"
            error = _open_with_system(path)
            return (False, error) if error else (True, f"已打开目录：{path}")

        try:
            runner = _script_runner(path)
        except RuntimeError as exc:
            return False, str(exc)

        if runner is None:
            # 认不出该怎么跑。没勾终端也没有额外参数时，交给系统按文件关联打开；
            # 勾了终端就只能让用户自己写命令——硬猜一个解释器只会报看不懂的错
            if item.terminal or extra:
                return False, (
                    f"认不出 {path.suffix or '这种文件'} 该怎么启动。"
                    "请在「命令」里写清，例如 java -jar xxx.jar"
                )
            error = _open_with_system(path)
            return (False, error) if error else (True, f"已启动：{path.name}")
        command = _compose(" ".join(_quote_token(t) for t in runner), extra)

        if cwd is None:
            cwd = str(path.parent)
        if item.terminal:
            return _spawn_terminal(command, cwd)
        try:
            # 整串交给 Windows 解析，不经过 cmd，省得闪一下黑框
            subprocess.Popen(
                command,
                shell=False,
                cwd=cwd,
                env=_child_env(),
                creationflags=_NO_WINDOW,
            )
            return True, f"已启动：{path.name}"
        except OSError as exc:
            return False, _describe_error(exc, "启动失败")

    if item.url.strip():
        return open_url(item.url, target)

    return False, "这条记录既没有路径也没有网址"


def open_url(url: str, target: str = "") -> tuple[bool, str]:
    url = resolve_placeholders(normalize_url(url), target)
    if not url:
        return False, "网址为空"
    if not _is_web_url(url):
        return False, "只支持 http / https 链接"
    if not webbrowser.open(_encode_url(url)):
        return False, "没能打开浏览器，检查一下系统默认浏览器设置"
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
        error = _open_with_system(path)
        return (False, error) if error else (True, "已在资源管理器中定位")
    try:
        subprocess.Popen(
            ["explorer", "/select,", str(path)], env=_child_env()
        )
    except OSError as exc:
        return False, _describe_error(exc, "打不开资源管理器")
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
