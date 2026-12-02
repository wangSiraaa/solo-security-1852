"""档案中心借档柜岗位停用处置 —— 领域模型。

本模块只定义数据结构与常量；判定逻辑在 :mod:`archive_center.authority`
与 :mod:`archive_center.impact`，处置流程在 :mod:`archive_center.desk`。

时间一律使用 naive ``datetime``，表示档案中心场景内的本地挂钟时间。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence


def at(text: str) -> datetime:
    """Parse ``YYYY-MM-DD HH:MM`` (or ``YYYY-MM-DD``) into a datetime."""
    text = text.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"cannot parse scenario time: {text!r}")


def hm(t: datetime) -> str:
    return t.strftime("%H:%M")


def mdhm(t: datetime) -> str:
    return t.strftime("%m-%d %H:%M")


# ---------------------------------------------------------------------------
# 组织与柜别
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Person:
    pid: str
    name: str
    title: str = ""
    qualifications: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Cabinet:
    cid: str
    name: str
    row: str = "同排"
    desk: str = "柜席"


@dataclass(frozen=True)
class RoleDep:
    """某柜功能对一个班角色的要求。

    ``key_id`` 非空时还要求对应实物钥匙此刻在该角色掌席人手中并已亲认。
    ``independent_of`` 用于东柜发鉴真卷：独立核人不得与发卷掌席为同一人。
    """

    role: str
    qual: str
    seat: str
    key_id: Optional[str] = None
    independent_of: Optional[str] = None
    label: str = ""


@dataclass(frozen=True)
class PermDep:
    group: str
    perm: str
    seat: str
    label: str = ""


@dataclass(frozen=True)
class FunctionSpec:
    fid: str
    name: str
    cid: str
    requires: Sequence[Any]  # RoleDep | PermDep
    needs_item: bool = False
    high_security: bool = False


# ---------------------------------------------------------------------------
# 实挂班册 / 在场目视
# ---------------------------------------------------------------------------

@dataclass
class RosterEntry:
    """实挂班册中的一行。

    ``mounted_at`` 是这一行实际被挂上班册的时刻；次日补录的行
    ``mounted_at`` 落在次日，不能回溯改变昨天撤岗的范围。
    """

    person: str
    seat: str
    role: str
    qual: str
    start: datetime
    end: datetime
    mounted_at: datetime
    cabinet: Optional[str] = None
    shift: str = "day"
    active: bool = True

    def covers(self, t: datetime, *, role: Optional[str] = None,
              qual: Optional[str] = None, seat: Optional[str] = None,
              mounted_by: Optional[datetime] = None) -> bool:
        if not self.active:
            return False
        if not (self.start <= t < self.end):
            return False
        if mounted_by is not None and self.mounted_at > mounted_by:
            return False
        if role is not None and self.role != role:
            return False
        if qual is not None and self.qual != qual:
            return False
        if seat is not None and self.seat != seat:
            return False
        return True


@dataclass
class Presence:
    """掌席人在某席位的在场与目视确认记录。"""

    person: str
    seat: str
    start: datetime
    end: Optional[datetime] = None
    visual_confirmed: bool = True
    face_signed: bool = False

    def covers(self, t: datetime) -> bool:
        if t < self.start:
            return False
        return self.end is None or t < self.end


@dataclass
class PostSignback:
    """新在岗者当面签回停用职责的记录。"""

    person: str
    seat: str
    post: str
    signed_at: datetime
    witness: str = "保全方"
    face_to_face: bool = True


# ---------------------------------------------------------------------------
# 签过的权限组与在手钥匙
# ---------------------------------------------------------------------------

@dataclass
class PermissionGrant:
    """保全方签定的权限组中、授予某人某权限的一条有效授权。"""

    group: str
    perm: str
    holder: str
    seat: str
    valid_from: datetime
    valid_to: datetime
    signed_at: datetime
    signer: str = "秦保全（保全方）"
    visual_zones: tuple[str, ...] = ()  # 该席位目视可及的柜别
    receipt: Optional[Dict[str, Any]] = None

    def valid_at(self, t: datetime) -> bool:
        return self.valid_from <= t < self.valid_to


@dataclass
class KeyTransfer:
    key_id: str
    cabinet: str
    from_holder: str
    to_holder: str
    at: datetime


@dataclass
class KeyState:
    key_id: str
    cabinet: str
    label: str
    holder: str
    confirmed_by: Optional[str] = None
    confirmed_at: Optional[datetime] = None
    transfers: List[KeyTransfer] = field(default_factory=list)

    def transfer(self, to_holder: str, at: datetime) -> KeyTransfer:
        tr = KeyTransfer(self.key_id, self.cabinet, self.holder, to_holder, at)
        self.transfers.append(tr)
        self.holder = to_holder
        self.confirmed_by = None
        self.confirmed_at = None
        return tr

    def confirm_by_new_holder(self, person: str, at: datetime) -> None:
        if person != self.holder:
            raise ValueError(
                f"新钥确认人 {person} 不是当前持钥人 {self.holder}（{self.key_id}）"
            )
        self.confirmed_by = person
        self.confirmed_at = at

    def confirmed_for(self, person: str, t: datetime) -> bool:
        return (
            self.holder == person
            and self.confirmed_by == person
            and self.confirmed_at is not None
            and self.confirmed_at <= t
        )


# ---------------------------------------------------------------------------
# 接件台：案卷 / 期限 / 现场件位 / 实际交付
# ---------------------------------------------------------------------------

@dataclass
class ArchiveItem:
    item_id: str
    case_ref: str
    title: str
    location: str               # 柜别 cid 或收件席/席位 id
    location_kind: str = "CABINET"  # CABINET | DESK | SEAT | IN_TRANSIT
    location_label: str = ""
    marked_not_collected: bool = False
    marked_at: Optional[datetime] = None
    collected: bool = False
    collected_by: Optional[str] = None
    collected_at: Optional[datetime] = None

    def move_to(self, location: str, kind: str, label: str, at: datetime,
                *, mark_not_collected: bool = False) -> None:
        self.location = location
        self.location_kind = kind
        self.location_label = label
        if mark_not_collected:
            self.marked_not_collected = True
            self.marked_at = at


@dataclass
class Commission:
    ref: str
    client: str
    case_ref: str
    cabinet: str
    fid: str
    item_ids: List[str]
    applied_at: datetime
    deadline: Optional[datetime] = None
    legal: bool = True
    approvals_complete: bool = True
    appointment_open_note: Optional[str] = None
    batch_ref: Optional[str] = None
    note: str = ""


@dataclass
class Delivery:
    delivery_id: str
    commission_ref: str
    case_ref: str
    cabinet: str
    fid: str
    item_ids: List[str]
    delivered_at: datetime
    operator_actors: Dict[str, str]
    recipient: str
    late: bool = False
    deadline: Optional[datetime] = None
    seq: int = 0


RECEIPT_REFUSE = "REFUSE"        # 具名拒办
RECEIPT_RESUME = "RESUME"        # 恢复
RECEIPT_RELOCATE = "RELOCATE"    # 改变地点

RECEIPT_KIND_CN = {
    RECEIPT_REFUSE: "具名拒办回单",
    RECEIPT_RESUME: "恢复回单",
    RECEIPT_RELOCATE: "改变地点回单",
}


@dataclass
class Receipt:
    receipt_id: str
    at: datetime
    issued_by: str               # 具名经营员
    kind: str
    commission_ref: str
    client: str
    reason: str
    basis_codes: List[str]
    new_location: Optional[str] = None
    new_location_label: Optional[str] = None
    seal: Optional[Dict[str, Any]] = None

    def title(self) -> str:
        return RECEIPT_KIND_CN.get(self.kind, self.kind)


# ---------------------------------------------------------------------------
# 判定结果
# ---------------------------------------------------------------------------

@dataclass
class CheckResult:
    code: str
    ok: bool
    detail: str
    dep_kind: str = ""           # ROSTER | KEY | PERM | VERIFY | ITEM | APP
    person: Optional[str] = None
    cabinet: Optional[str] = None


@dataclass
class Assessment:
    cid: str
    fid: str
    at: datetime
    ok: bool
    checks: List[CheckResult] = field(default_factory=list)
    actors: Dict[str, str] = field(default_factory=dict)
    blockers: List[CheckResult] = field(default_factory=list)

    def codes(self) -> List[str]:
        return [b.code for b in self.blockers]

    def summary(self) -> str:
        if self.ok:
            actors = "、".join(f"{role}={pid}" for role, pid in sorted(self.actors.items()))
            return f"{self.fid}@{mdhm(self.at)} 可办（{actors}）"
        return f"{self.fid}@{mdhm(self.at)} 不可办：" + "；".join(
            f"[{b.code}] {b.detail}" for b in self.blockers
        )


@dataclass
class CabinetVerdict:
    cid: str
    name: str
    stop_functions: List[str] = field(default_factory=list)   # fid
    open_functions: List[str] = field(default_factory=list)     # fid
    reasons: List[str] = field(default_factory=list)


@dataclass
class WithdrawalScope:
    """一次撤岗/缺员在某一时刻识别出的处置范围。"""

    event_id: str
    person: str
    seat: str
    at: datetime
    trigger: str
    affected: List[Dict[str, Any]] = field(default_factory=list)
    # [{cid, cname, fid, fname, missing, commission_refs:[...]}]
    cabinet_verdicts: List[CabinetVerdict] = field(default_factory=list)
    alternatives: List[str] = field(default_factory=list)
    explanation_for_supervisor: List[str] = field(default_factory=list)
    answer_cabinet: Optional[str] = None
    answer_text: str = ""


@dataclass
class RecoverySlip:
    """每柜一张的恢复联（本实现采用的恢复办法）。"""

    slip_id: str
    cid: str
    functions: List[str]
    created_at: datetime
    new_holder: Optional[str] = None
    signback_at: Optional[datetime] = None
    key_confirm_at: Optional[datetime] = None
    ready_at: Optional[datetime] = None
    opened_at: Optional[datetime] = None
    status: str = "PENDING"     # PENDING | READY | OPEN | WAITING | IDLE
    dep_rows: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class ReconcileRow:
    """共用权限换人后，逐柜核去向的一行。"""

    at: datetime
    group: str
    perm: str
    new_holder: str
    cid: str
    cname: str
    perm_ok: bool
    key_ok: bool
    roster_ok: bool
    item_rows: List[Dict[str, Any]] = field(default_factory=list)
    ok: bool = False
    findings: List[str] = field(default_factory=list)
