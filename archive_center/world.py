"""档案中心场景世界：柜别目录、功能目录与全部在管事实。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from .model import (
    ArchiveItem,
    Cabinet,
    Commission,
    Delivery,
    FunctionSpec,
    KeyState,
    PermDep,
    PermissionGrant,
    Person,
    Presence,
    PostSignback,
    Receipt,
    RecoverySlip,
    RoleDep,
    RosterEntry,
    ReconcileRow,
)


# 同排四柜。西/东是本次委托的主角；北柜共用馆域临时鉴封组；南柜完全独立。
CABINETS: Dict[str, Cabinet] = {
    "W": Cabinet("W", "西柜", row="档案中心一层·同排甲列", desk="西柜收件席"),
    "E": Cabinet("E", "东柜", row="档案中心一层·同排甲列", desk="东柜发卷席"),
    "N": Cabinet("N", "北柜", row="档案中心一层·同排甲列", desk="北柜席"),
    "S": Cabinet("S", "南柜", row="档案中心一层·同排甲列", desk="南柜席"),
}

# 席位 id 与柜别的绑定（GATE_SEAT 是保全方设的馆域共用目视席）。
SEAT_CABINET: Dict[str, str] = {
    "W_SEAT": "W",
    "E_SEAT": "E",
    "E_VERIFY_SEAT": "E",
    "N_SEAT": "N",
    "S_SEAT": "S",
    "GATE_SEAT": "GATE",
    "W_DESK": "W",
}

FUNCTIONS: Dict[str, FunctionSpec] = {
    "W_BORROW": FunctionSpec(
        "W_BORROW", "西柜借档发卷", "W",
        [
            RoleDep(role="CUSTODIAN", qual="Q_W_CUSTODY", seat="W_SEAT",
                    key_id="KEY_W", label="西柜保管员当班且持西柜钥"),
            PermDep(group="PG_W", perm="P_W_ISSUE", seat="W_SEAT",
                    label="西柜借档放行权限（PG_W）"),
        ],
        needs_item=True,
    ),
    "W_JIEKU": FunctionSpec(
        "W_JIEKU", "西柜接库签收", "W",
        [
            RoleDep(role="CUSTODIAN", qual="Q_W_CUSTODY", seat="W_SEAT",
                    key_id="KEY_W", label="西柜保管员当班且持西柜钥"),
            PermDep(group="PG_W", perm="P_W_CUSTODY", seat="W_SEAT",
                    label="西柜接库签收权限（PG_W）"),
        ],
        needs_item=False,
    ),
    "E_JIANZHEN": FunctionSpec(
        "E_JIANZHEN", "东柜发鉴真卷", "E",
        [
            RoleDep(role="OPERATOR", qual="Q_E_OP", seat="E_SEAT",
                    key_id="KEY_E", label="东柜发卷掌席（班段内、持东柜钥）"),
            RoleDep(role="VERIFIER", qual="Q_E_VERIFY", seat="E_VERIFY_SEAT",
                    independent_of="OPERATOR",
                    label="东柜独立核人（须与发卷掌席不同人）"),
            PermDep(group="PG_E", perm="P_E_OP", seat="E_SEAT",
                    label="东柜发卷操作权限（PG_E）"),
            PermDep(group="PG_E", perm="P_E_VERIFY", seat="E_VERIFY_SEAT",
                    label="东柜独立核验权限（PG_E）"),
            PermDep(group="PG_GATE", perm="P_GATE_SEAL", seat="GATE_SEAT",
                    label="馆域共用临时鉴封权限（PG_GATE，保全方签定）"),
        ],
        needs_item=True,
        high_security=True,
    ),
    "N_BORROW": FunctionSpec(
        "N_BORROW", "北柜普通借档", "N",
        [
            RoleDep(role="CUSTODIAN", qual="Q_N_CUSTODY", seat="N_SEAT",
                    key_id="KEY_N", label="北柜保管员当班且持北柜钥"),
            PermDep(group="PG_N", perm="P_N_ISSUE", seat="N_SEAT",
                    label="北柜借档权限（PG_N）"),
        ],
        needs_item=True,
    ),
    "N_GAOFANG": FunctionSpec(
        "N_GAOFANG", "北柜高值核放", "N",
        [
            RoleDep(role="CUSTODIAN", qual="Q_N_CUSTODY", seat="N_SEAT",
                    key_id="KEY_N", label="北柜保管员当班且持北柜钥"),
            PermDep(group="PG_N", perm="P_N_ISSUE", seat="N_SEAT",
                    label="北柜借档权限（PG_N）"),
            PermDep(group="PG_GATE", perm="P_GATE_SEAL", seat="GATE_SEAT",
                    label="馆域共用临时鉴封权限（PG_GATE）"),
        ],
        needs_item=True,
        high_security=True,
    ),
    "S_BORROW": FunctionSpec(
        "S_BORROW", "南柜普通借档", "S",
        [
            RoleDep(role="CUSTODIAN", qual="Q_S_CUSTODY", seat="S_SEAT",
                    key_id="KEY_S", label="南柜保管员当班且持南柜钥"),
            PermDep(group="PG_S", perm="P_S_ISSUE", seat="S_SEAT",
                    label="南柜借档权限（PG_S）"),
        ],
        needs_item=True,
    ),
}

BY_CABINET: Dict[str, List[str]] = {}
for _fid, _spec in FUNCTIONS.items():
    BY_CABINET.setdefault(_spec.cid, []).append(_fid)


@dataclass
class ArchiveWorld:
    people: Dict[str, Person] = field(default_factory=dict)
    roster: List[RosterEntry] = field(default_factory=list)
    presence: List[Presence] = field(default_factory=list)
    signbacks: List[PostSignback] = field(default_factory=list)
    grants: List[PermissionGrant] = field(default_factory=list)
    keys: Dict[str, KeyState] = field(default_factory=dict)
    items: Dict[str, ArchiveItem] = field(default_factory=dict)
    commissions: Dict[str, Commission] = field(default_factory=dict)
    deliveries: List[Delivery] = field(default_factory=list)
    receipts: List[Receipt] = field(default_factory=list)
    slips: Dict[str, RecoverySlip] = field(default_factory=dict)
    reconciliations: List[ReconcileRow] = field(default_factory=list)
    withdrawal_scopes: List[Any] = field(default_factory=list)
    seq: int = 0

    # ------------------------------------------------------------- lookups
    def person_name(self, pid: str) -> str:
        p = self.people.get(pid)
        return p.name if p else pid

    def next_id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}-{self.seq:04d}"

    def roster_at(
        self,
        t: datetime,
        *,
        role: Optional[str] = None,
        qual: Optional[str] = None,
        seat: Optional[str] = None,
        mounted_by: Optional[datetime] = None,
    ) -> List[RosterEntry]:
        return [
            e for e in self.roster
            if e.covers(t, role=role, qual=qual, seat=seat, mounted_by=mounted_by)
        ]

    def presence_at(self, person: str, seat: str, t: datetime) -> Optional[Presence]:
        for p in self.presence:
            if p.person == person and p.seat == seat and p.covers(t):
                return p
        return None

    def signback_at(self, person: str, seat: str, by: datetime) -> Optional[PostSignback]:
        hits = [s for s in self.signbacks if s.person == person and s.seat == seat
                and s.face_to_face and s.signed_at <= by]
        return max(hits, key=lambda s: s.signed_at) if hits else None

    def grants_for(self, group: str, perm: str, t: datetime) -> List[PermissionGrant]:
        return [
            g for g in self.grants
            if g.group == group and g.perm == perm and g.valid_at(t)
        ]

    def commission_for_items(self, c: Commission) -> List[ArchiveItem]:
        return [self.items[i] for i in c.item_ids if i in self.items]

    def deliveries_for(self, ref: str) -> List[Delivery]:
        return [d for d in self.deliveries if d.commission_ref == ref]

    def receipt_for(self, ref: str, kind: Optional[str] = None) -> List[Receipt]:
        return [r for r in self.receipts if r.commission_ref == ref
                and (kind is None or r.kind == kind)]
