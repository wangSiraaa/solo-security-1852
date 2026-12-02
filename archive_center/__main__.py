"""``python3 -m archive_center`` 入口。

用法：
    python3 -m archive_center                # 跑全部情景并打印中文验收报告
    python3 -m archive_center answer        # 只打印开场问题的直接答案
    python3 -m archive_center check         # 只跑验收检查，失败时退出码 1
"""

from __future__ import annotations

import sys

from .report import render_answer, render_report
from .scenarios import case_opening_answer, run_all


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "demo"

    if command == "answer":
        case = case_opening_answer()
        print(render_answer(case))
        return 0 if case.passed else 1

    suite = run_all()
    if command == "check":
        for case in suite.cases:
            print(f"{'PASS' if case.passed else 'FAIL'}  {case.key}: "
                  f"{sum(1 for c in case.checks if c.passed)}/{len(case.checks)}")
        if not suite.all_passed:
            for c in suite.failed_checks():
                print(f"  FAIL {c.name}: {c.detail}")
            return 1
        print(f"ALL {sum(len(c.checks) for c in suite.cases)} CHECKS PASSED")
        return 0

    print(render_report(suite))
    return 0 if suite.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
