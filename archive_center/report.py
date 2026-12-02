"""把情景套件渲染成中文终端报告。"""

from __future__ import annotations

from typing import List

from .scenarios import CaseResult, SuiteResult


def _check_line(c: object) -> str:
    mark = "✅" if c.passed else "❌"  # type: ignore[attr-defined]
    line = f"  {mark} {c.name}"  # type: ignore[attr-defined]
    if not c.passed and c.detail:  # type: ignore[attr-defined]
        line += f"\n       ↳ {c.detail}"
    return line


def render_case(case: CaseResult, index: int) -> str:
    out: List[str] = []
    out.append("")
    out.append("─" * 78)
    out.append(f"情景 {index}：{case.title}")
    out.append("─" * 78)
    for line in case.trace:
        out.append(line if line else "")
    out.append("")
    passed = sum(1 for c in case.checks if c.passed)
    total = len(case.checks)
    out.append(f"验收检查（{passed}/{total} 通过）：")
    for c in case.checks:
        out.append(_check_line(c))
    if not case.passed:
        out.append(f"  ⚠ 本情景存在未通过检查：{[c.name for c in case.checks if not c.passed]}")
    return "\n".join(out)


def render_report(suite: SuiteResult) -> str:
    out: List[str] = []
    out.append("=" * 78)
    out.append("档案中心 · 借档柜岗位停用处置 —— 情景演练与验收报告")
    out.append("（在旧接带系统 duty-tape 验签班册之上新增的岗位停用处置模块）")
    out.append("=" * 78)

    opening = next((c for c in suite.cases if c.key == "opening"), None)
    if opening is not None:
        out.append("")
        out.append("【先回答开场问题】少一个临时权限员，应该停掉哪一个借档柜？")
        out.append("-" * 78)
        out.append(opening.answer)
        out.append("")
        out.append("完整主管解释与逐条验收见下方“情景 1”。")

    for i, case in enumerate(suite.cases, 1):
        out.append(render_case(case, i))

    total_checks = sum(len(c.checks) for c in suite.cases)
    passed_checks = sum(1 for c in suite.cases for ch in c.checks if ch.passed)
    out.append("")
    out.append("=" * 78)
    if suite.all_passed:
        out.append(f"全部 {len(suite.cases)} 个情景、{passed_checks}/{total_checks} 条检查通过。")
        out.append("结论：开场问题答案为停【东柜】鉴真发卷口；甲乙交接合法交卷；班段变异")
        out.append("      与实物改位均被正确拦截；西柜先开、东柜随共享依赖恢复后开，交付真值")
        out.append("      与不同步影响可核；补录不回溯；恢复联与逐柜核去向、换人两次演示成立。")
    else:
        out.append(f"存在失败检查：{passed_checks}/{total_checks} 通过")
        for c in suite.failed_checks():
            out.append(f"  ❌ {c.name} — {c.detail}")
    out.append("=" * 78)
    return "\n".join(out)


def render_answer(case: CaseResult) -> str:
    lines = ["=" * 78, "开场问题答案", "=" * 78, case.answer, ""]
    for line in case.trace:
        lines.append(line)
    return "\n".join(lines)
