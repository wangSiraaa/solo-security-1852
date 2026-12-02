#!/usr/bin/env python3
"""档案中心岗位停用处置 · 可运行情景演示。

与旧系统演示 ``demo.py`` 并列：本脚本运行 archive_center 全部题设情景，
打印完整中文报告；任一验收检查失败则以非零码退出。

    python3 archive_demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# 允许从任意工作目录启动：把仓库根目录放入 sys.path。
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from archive_center.report import render_report  # noqa: E402
from archive_center.scenarios import run_all  # noqa: E402


def main() -> int:
    suite = run_all()
    print(render_report(suite))
    if not suite.all_passed:
        print("\n[archive_demo] 存在未通过的验收检查。", file=sys.stderr)
        return 1
    print("\n[archive_demo] 全部情景验收通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
