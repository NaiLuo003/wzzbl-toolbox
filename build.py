# coding: utf-8
"""用 Nuitka 打包成免安装的 Windows 程序。

在项目之外的干净目录里构建，为的是三件事：
  1. 不把开发机的项目路径（含用户名）编进二进制
  2. 不让 data.json / config.json / docs 之类混进发布包
  3. 绕开中文路径——mingw 工具链对非 ASCII 路径不一定友好

用法：
    python build.py                # 构建到 dist/
    python build.py --onefile      # 打成单个 exe（启动慢几秒，但只有一个文件）
    python build.py --keep-build   # 保留中间产物，排查构建问题用
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from app import APP_CODENAME, APP_VERSION  # noqa: E402 - 版本号只在 app/__init__.py 里维护一份

EXE_NAME = "NailuoToolbox"          # 用 ASCII 命名，避开下载、杀软环节的编码问题
DISPLAY_NAME = "为指针变量工具箱"
# 发布目录带版本号，方便同时留几个版本
OUTPUT_NAME = f"{DISPLAY_NAME}v{APP_VERSION}"


def win_version(version: str) -> str:
    """Windows 版本资源要四段式：1.1 -> 1.1.0.0。

    不跟着 APP_VERSION 走的话，exe 属性里显示的版本会和发布版本对不上。
    """
    parts = (version.split(".") + ["0", "0", "0", "0"])[:4]
    return ".".join(parts)

# 只有这些会进构建目录；data.json / config.json / docs / CLAUDE.md 一律不进去
COPY_FILES = ("run.py",)
COPY_DIRS = ("app",)
COPY_DATA = (
    "data.example.json",
    "backgrounds/README.txt",
    "backgrounds/default.jpg",
    "ico/icon.ico",
)

# exe 自己带的图标（资源管理器里显示的那个）。不写这行只有安装程序有图标，
# exe 是默认的空图标。运行时窗口图标另外从 app_root()/ico/icon.ico 读。
APP_ICON = "ico/icon.ico"

SKIP = shutil.ignore_patterns(
    "__pycache__", "*.pyc", ".idea", ".git", "dist", "build", ".venv", "venv"
)

# Qt 插件类别。multimedia 必须显式列出来：视频背景是延迟 import 的
# （在 _load_video 函数体内），Nuitka 的插件探测扫不到，不写就打包成
# 一个「视频背景点了没反应」的版本。
QT_PLUGINS = "iconengines,imageformats,platforms,styles,tls,multimedia"

USAGE = """{name}
{line}

免安装版，双击 {exe} 即可运行。

· data.json、config.json 会在首次使用时生成在程序同目录，换电脑直接拷走即可
· 想先看看有内容的样子，把 data.example.json 复制成 data.json
· 程序出错会把堆栈写到同目录的 error.log
· 视频背景需要程序目录里的 Qt 多媒体组件，别单独把 exe 拎出来

项目地址与源码：见仓库 README
"""


def pick_staging() -> Path:
    """挑一个干净且路径里不含用户名的构建目录。"""
    drive = PROJECT.drive or "C:"
    candidate = Path(f"{drive}/toolbox-build")
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".writable"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        return candidate
    except OSError:
        return Path(tempfile.mkdtemp(prefix="toolbox-build-"))


def stage(target: Path) -> None:
    """把要发布的文件复制到构建目录。"""
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    for name in COPY_FILES + COPY_DATA:
        src = PROJECT / name
        if not src.exists():
            print(f"  ! 缺少 {name}，跳过")
            continue
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for name in COPY_DIRS:
        shutil.copytree(PROJECT / name, target / name, ignore=SKIP)

    # 兜底：万一有本机数据混进来，当场删掉，绝不带进发布包
    for stray in ("data.json", "config.json", "error.log"):
        path = target / stray
        if path.exists():
            path.unlink()
            print(f"  ! 从构建目录移除了 {stray}")


def build(staging: Path, onefile: bool, keep: bool) -> Path:
    """在 staging 里跑 Nuitka，返回产出的 .dist 目录。"""
    cmd = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--enable-plugin=pyside6",
        "--assume-yes-for-downloads",
        f"--include-qt-plugins={QT_PLUGINS}",
        f"--windows-icon-from-ico={APP_ICON}",
        f"--output-filename={EXE_NAME}.exe",
        "--output-dir=dist",
        f"--company-name=NaiLuo003",
        f"--product-name={DISPLAY_NAME}",
        "--file-description=本地工具与 Web 资料管理器",
        f"--file-version={win_version(APP_VERSION)}",
        f"--product-version={win_version(APP_VERSION)}",
        "--copyright=MIT License",
    ]
    if onefile:
        cmd.append("--onefile")
    else:
        cmd.append("--windows-console-mode=disable")

    for name in COPY_DATA:
        cmd.append(f"--include-data-files={name}={name}")

    if not keep:
        cmd.append("--remove-output")

    cmd.append("run.py")

    print("  构建命令：")
    print("   ", " ".join(cmd[:8]), "…")
    result = subprocess.run(cmd, cwd=staging)
    if result.returncode != 0:
        raise SystemExit(f"Nuitka 构建失败，退出码 {result.returncode}")

    if onefile:
        return staging / "dist" / f"{EXE_NAME}.exe"

    # 注意：.dist 目录是按入口脚本命名的（run.dist），跟 --output-filename 无关，
    # exe 才叫 NailuoToolbox.exe
    candidates = [p for p in (staging / "dist").glob("*.dist") if p.is_dir()]
    if not candidates:
        raise SystemExit(f"没找到 .dist 目录：{staging / 'dist'}")
    return candidates[0]


def verify(path: Path) -> None:
    """构建产物自检：确认没有本机数据混进去，该带的插件也带上了。"""
    if not path.exists():
        raise SystemExit(f"没找到构建产物：{path}")

    root = path if path.is_dir() else path.parent

    leaks = [p.name for p in root.rglob("*")
             if p.is_file() and p.name in ("data.json", "config.json", "error.log")]
    print("  数据文件泄漏 ->", "发现 " + str(leaks) if leaks else "干净")

    if path.is_dir():
        plugins = [p.name for p in root.rglob("*.dll") if "multimedia" in str(p.parent).lower()]
        print("  多媒体插件   ->",
              "，".join(sorted(set(plugins))) if plugins else "缺失！视频背景会失效")
        template = root / "data.example.json"
        print("  示例数据模板 ->", "已包含" if template.exists() else "缺失")
        default_bg = root / "backgrounds" / "default.jpg"
        print("  默认背景图   ->", "已包含" if default_bg.exists() else "缺失（回退到渐变背景）")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--onefile", action="store_true", help="打成单个 exe")
    parser.add_argument("--keep-build", action="store_true", help="保留中间产物")
    args = parser.parse_args()

    staging_root = pick_staging()
    staging = staging_root / "src"
    print(f"构建目录：{staging_root}")
    print("  提示：放在项目之外，是为了不让开发机路径编进二进制")
    print()

    print("1/4 复制干净源码…")
    stage(staging)

    print("2/4 运行 Nuitka（首次构建要几分钟）…")
    produced = build(staging, args.onefile, args.keep_build)

    print("3/4 复制产物到 dist/…")
    out_dir = PROJECT / "dist"
    out_dir.mkdir(exist_ok=True)
    if args.onefile:
        target = out_dir / f"{EXE_NAME}.exe"
        shutil.copy2(produced, target)
    else:
        target = out_dir / OUTPUT_NAME
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(produced, target)
        title = f"{DISPLAY_NAME} v{APP_VERSION} · {APP_CODENAME}"
        (target / "使用说明.txt").write_text(
            USAGE.format(name=title, line="=" * len(title) * 2,
                         exe=f"{EXE_NAME}.exe"),
            encoding="utf-8",
        )

    print("4/4 自检…")
    verify(target)

    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    print(f"  产物：{target}")
    print(f"  大小：{size / 1024 / 1024:.0f} MB")
    print()
    print("完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
