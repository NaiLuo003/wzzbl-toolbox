# coding: utf-8
"""为指针变量工具箱 —— 本地工具与 Web 资料管理器。

用法：
    python run.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
