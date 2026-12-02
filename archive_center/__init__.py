"""档案中心岗位停用处置模块。

在旧接带系统 ``duty_tape``（验封/重开/实挂班册查询）之上，为档案中心
补充借档柜岗位停用处置：影响范围识别、具名回单、每柜恢复联、共用权限
逐柜核去向与全套题设情景验收。

入口：``python3 -m archive_center``（完整演练报告）或
``python3 -m archive_center answer``（只输出开场问题答案）。
"""

from .desk import ArchiveDesk
from .model import (
    RECEIPT_REFUSE,
    RECEIPT_RESUME,
    RECEIPT_RELOCATE,
    Assessment,
    Receipt,
    RecoverySlip,
)
from .scenarios import CaseResult, SuiteResult, run_all
from .authority import assess
from .impact import analyze_withdrawal

__all__ = [
    "ArchiveDesk",
    "Assessment",
    "Receipt",
    "RecoverySlip",
    "CaseResult",
    "SuiteResult",
    "run_all",
    "assess",
    "analyze_withdrawal",
    "RECEIPT_REFUSE",
    "RECEIPT_RESUME",
    "RECEIPT_RELOCATE",
]

__version__ = "0.1.0"
