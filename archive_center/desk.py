"""档案中心岗位停用处置台：把判定引擎串成可审计的处置流程。

实现题目允许二选一的**每柜恢复联**办法：

- 每柜一张恢复联；新在岗者当面签回、本柜新钥亲自确认、本柜所有依赖
  在时刻 t 复验齐，才允许开柜；齐备的柜先开，空柜可各等；
- 共用权限换人时，对每个引用该权限的柜逐柜核权限/班卷/钥匙/实物去向，
  一个柜的件位异常只挡该柜，不连带已就绪的其他柜。

所有动作追加写入哈希链审计账本；回单由公开测试封条器具名签章。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from duty_tape.sealer import TestSealer

from .audit import AuditLog
from .authority import assess
from .model import (
    RECEIPT_REFUSE,
    ArchiveItem,
    Commission,
    Delivery,
    Receipt,
    RecoverySlip,
    ReconcileRow,
)
from .world import BY_CABINET, CABINETS, FUNCTIONS, SEAT_CABINET, ArchiveWorld


class ArchiveDesk:
    def __init__(
        self,
        world: Optional[ArchiveWorld] = None,
        *,
        audit_path: Optional[str] = None,
        sealer: Optional[TestSealer] = None,
        operator: str = "林理（经营员）",
    ) -> None:
        self.world = world or ArchiveWorld()
        self.audit = AuditLog(audit_path)
        self.sealer = sealer or TestSealer()
        self.operator = operator

    # ------------------------------------------------------------- 登记事实
    def add_person(self, pid: str, name: str, title: str = "", quals=()) -> None:
        from .model import Person

        self.world.people[pid] = Person(pid=pid, name=name, title=title,
                                        qualifications=frozenset(quals))

    def mount_roster(self, entries: List[Any], *, note: str = "实挂班册挂载") -> None:
        self.world.roster.extend(entries)
        self.audit.append("roster_mounted", count=len(entries), note=note,
                           persons=sorted({e.person for e in entries}))

    def sign_grant(self, *, group: str, perm: str, holder: str, seat: str,
                   valid_from: datetime, valid_to: datetime, signed_at: datetime,
                   visual_zones=(), signer: str = "秦保全（保全方）") -> Any:
        from .model import PermissionGrant

        payload = {
            "schema": "archive-center.permission-group/v1",
            "group": group, "perm": perm, "holder": holder, "seat": seat,
            "valid_from": valid_from.isoformat(), "valid_to": valid_to.isoformat(),
            "signed_at": signed_at.isoformat(), "signer": signer,
            "visual_zones": list(visual_zones),
        }
        receipt = self.sealer.seal(payload)
        grant = PermissionGrant(
            group=group, perm=perm, holder=holder, seat=seat,
            valid_from=valid_from, valid_to=valid_to, signed_at=signed_at,
            signer=signer, visual_zones=tuple(visual_zones), receipt=receipt,
        )
        self.world.grants.append(grant)
        self.audit.append("permission_group_signed", group=group, perm=perm,
                          holder=holder, seat=seat, signed_at=signed_at.isoformat(),
                          signer=signer, sealer_id=self.sealer.sealer_id)
        return grant

    def record_presence(self, person: str, seat: str, start: datetime,
                        end: Optional[datetime] = None, *,
                        visual_confirmed: bool = True, face_signed: bool = False) -> None:
        from .model import Presence

        self.world.presence.append(Presence(
            person=person, seat=seat, start=start, end=end,
            visual_confirmed=visual_confirmed, face_signed=face_signed))
        self.audit.append("presence_recorded", person=person, seat=seat,
                          start=start.isoformat(), end=end.isoformat() if end else None,
                          visual_confirmed=visual_confirmed)

    def end_presence(self, person: str, seat: str, at: datetime) -> None:
        """Close the currently covering presence interval (person leaves the seat)."""
        for p in self.world.presence:
            if p.person == person and p.seat == seat and p.covers(at):
                p.end = at
                self.audit.append("presence_ended", person=person, seat=seat,
                                  at=at.isoformat())
                return
        self.audit.append("presence_end_missing", person=person, seat=seat,
                          at=at.isoformat())

    def close_grant(self, group: str, perm: str, holder: str, valid_to: datetime,
                    at: datetime, *, reason: str = "权限组变更") -> None:
        """Revoke/close one holder's grant effective at ``valid_to`` (append-only trail)."""
        closed = 0
        for g in self.world.grants:
            if g.group == group and g.perm == perm and g.holder == holder \
                    and g.valid_from <= at < g.valid_to:
                g.valid_to = valid_to
                closed += 1
        self.audit.append("permission_grant_closed", group=group, perm=perm,
                          holder=holder, valid_to=valid_to.isoformat(),
                          at=at.isoformat(), reason=reason, closed=closed)

    def sign_back(self, person: str, seat: str, post: str, at: datetime,
                  witness: str = "秦保全（保全方）") -> Any:
        """新在岗者当面签回停用职责。"""
        from .model import PostSignback

        sb = PostSignback(person=person, seat=seat, post=post, signed_at=at,
                          witness=witness, face_to_face=True)
        self.world.signbacks.append(sb)
        self.audit.append("post_signed_back", person=person, seat=seat, post=post,
                          at=at.isoformat(), witness=witness)
        return sb

    def register_key(self, key_id: str, cabinet: str, label: str, holder: str,
                     confirmed_at: Optional[datetime] = None) -> Any:
        from .model import KeyState

        key = KeyState(key_id=key_id, cabinet=cabinet, label=label, holder=holder,
                       confirmed_by=holder if confirmed_at is not None else None,
                       confirmed_at=confirmed_at)
        self.world.keys[key_id] = key
        return key

    def transfer_key(self, key_id: str, to_holder: str, at: datetime) -> Any:
        key = self.world.keys[key_id]
        tr = key.transfer(to_holder, at)
        self.audit.append("key_transferred", key=key_id, cabinet=key.cabinet,
                          **{"from": tr.from_holder, "to": to_holder},
                          at=at.isoformat())
        return tr

    def confirm_key(self, key_id: str, person: str, at: datetime) -> None:
        key = self.world.keys[key_id]
        key.confirm_by_new_holder(person, at)
        self.audit.append("new_key_confirmed", key=key_id, person=person,
                          at=at.isoformat())

    def add_item(self, item_id: str, case_ref: str, title: str, location: str,
                 location_kind: str = "CABINET", location_label: str = "") -> ArchiveItem:
        item = ArchiveItem(item_id=item_id, case_ref=case_ref, title=title,
                           location=location, location_kind=location_kind,
                           location_label=location_label or location)
        self.world.items[item_id] = item
        return item

    def move_item(self, item_id: str, location: str, kind: str, label: str,
                  at: datetime, *, mark_not_collected: bool = False) -> ArchiveItem:
        item = self.world.items[item_id]
        item.move_to(location, kind, label, at,
                     mark_not_collected=mark_not_collected)
        self.audit.append("item_relocated", item=item_id, to=location, kind=kind,
                          label=label, at=at.isoformat(),
                          mark_not_collected=mark_not_collected)
        return item

    def add_commission(self, *, ref: str, client: str, case_ref: str, cabinet: str,
                       fid: str, item_ids: List[str], applied_at: datetime,
                       deadline: Optional[datetime] = None, legal: bool = True,
                       approvals_complete: bool = True,
                       appointment_open_note: Optional[str] = None,
                       batch_ref: Optional[str] = None, note: str = "") -> Commission:
        c = Commission(
            ref=ref, client=client, case_ref=case_ref, cabinet=cabinet, fid=fid,
            item_ids=item_ids, applied_at=applied_at, deadline=deadline,
            legal=legal, approvals_complete=approvals_complete,
            appointment_open_note=appointment_open_note, batch_ref=batch_ref, note=note)
        self.world.commissions[ref] = c
        self.audit.append("commission_intake", ref=ref, client=client, case=case_ref,
                          cabinet=cabinet, fid=fid, items=item_ids,
                          deadline=deadline.isoformat() if deadline else None,
                          legal=legal, approvals_complete=approvals_complete)
        return c

    # ------------------------------------------------------------- 回单
    def issue_receipt(
        self,
        ref: str,
        kind: str,
        at: datetime,
        *,
        operator: Optional[str] = None,
        reason: Optional[str] = None,
        new_location: Optional[str] = None,
        new_location_label: Optional[str] = None,
    ) -> Receipt:
        c = self.world.commissions[ref]
        assessment = assess(self.world, c.cabinet, c.fid, at, c)
        codes = assessment.codes()
        operator = operator or self.operator
        if reason is None:
            if kind == RECEIPT_REFUSE:
                detail = "；".join(b.detail for b in assessment.blockers) or "此刻柜功能不具备"
                reason = (
                    f"存档结论（{c.fid}@{at:%H:%M}）：{detail}。"
                    "停用职责未经新在岗者当面签回前，预约时的开放说明不能代替此刻营业，"
                    "本委托此刻具名拒办，待恢复联就绪后按恢复回单再办。"
                )
            elif kind == "RESUME":
                reason = (
                    f"本柜恢复联已于 {at:%H:%M} 就绪并开柜：新在岗者当面签回、"
                    "新钥亲自确认、本柜全部依赖复验通过，准予恢复办理。"
                )
            else:
                reason = (
                    f"存档结论：所需实物现场件位变更为 {new_location_label or new_location}；"
                    "原柜此刻无法交付，出具改变地点回单，凭单到新件位办理；"
                    "收件席状态以件位记录为准（尚未领走不等于已交付）。"
                )
        payload = {
            "schema": "archive-center.receipt/v1",
            "receipt_id": self.world.next_id("RCP"),
            "at": at.isoformat(),
            "issued_by": operator,
            "kind": kind,
            "commission_ref": ref,
            "client": c.client,
            "reason": reason,
            "basis_codes": codes,
            "new_location": new_location,
        }
        seal = self.sealer.seal(payload)
        receipt = Receipt(
            receipt_id=payload["receipt_id"], at=at, issued_by=operator, kind=kind,
            commission_ref=ref, client=c.client, reason=reason, basis_codes=codes,
            new_location=new_location, new_location_label=new_location_label,
            seal=seal,
        )
        self.world.receipts.append(receipt)
        self.audit.append("receipt_issued", receipt_id=receipt.receipt_id,
                          kind=kind, ref=ref, issued_by=operator,
                          basis_codes=codes, at=at.isoformat())
        return receipt

    # ------------------------------------------------------------- 交卷
    def deliver(self, ref: str, at: datetime, recipient: str) -> Dict[str, Any]:
        c = self.world.commissions[ref]
        prior = self.world.deliveries_for(ref)
        if prior:
            self.audit.append("redelivery_prevented", ref=ref,
                              original_delivery=prior[0].delivery_id, at=at.isoformat())
            return {"status": "ALREADY_DELIVERED", "delivery": prior[0],
                    "assessment": None}

        assessment = assess(self.world, c.cabinet, c.fid, at, c)
        if not assessment.ok:
            self.audit.append("delivery_blocked", ref=ref, at=at.isoformat(),
                              codes=assessment.codes())
            return {"status": "BLOCKED", "assessment": assessment, "delivery": None}

        role_actors = {
            k: v for k, v in assessment.actors.items()
            if k in {"CUSTODIAN", "OPERATOR", "VERIFIER"}
        }
        late = bool(c.deadline and at > c.deadline)
        self.world.seq += 1
        delivery = Delivery(
            delivery_id=f"DLV-{self.world.seq:04d}",
            commission_ref=ref, case_ref=c.case_ref, cabinet=c.cabinet, fid=c.fid,
            item_ids=list(c.item_ids), delivered_at=at,
            operator_actors=role_actors, recipient=recipient,
            late=late, deadline=c.deadline, seq=len(self.world.deliveries) + 1,
        )
        self.world.deliveries.append(delivery)
        for item in self.world.commission_for_items(c):
            item.collected = True
            item.collected_by = recipient
            item.collected_at = at
        self.audit.append("file_delivered", delivery_id=delivery.delivery_id,
                          ref=ref, cabinet=c.cabinet, fid=c.fid,
                          at=at.isoformat(), recipient=recipient,
                          actors=role_actors, late=late,
                          deadline=c.deadline.isoformat() if c.deadline else None)
        return {"status": "DELIVERED", "delivery": delivery, "assessment": assessment}

    def process_pending(self, at: datetime, *, recipient_hint: Optional[str] = None) -> List[Dict[str, Any]]:
        outcomes = []
        for ref, c in list(self.world.commissions.items()):
            if self.world.deliveries_for(ref):
                continue
            recipient = recipient_hint or c.client
            outcomes.append({"ref": ref, **self.deliver(ref, at, recipient)})
        return outcomes

    # ------------------------------------------------------------- 恢复联
    def create_slip(self, cid: str, functions: List[str], at: datetime,
                    new_holder: Optional[str] = None) -> RecoverySlip:
        slip = RecoverySlip(
            slip_id=self.world.next_id("SLIP"), cid=cid, functions=list(functions),
            created_at=at, new_holder=new_holder)
        self.world.slips[cid] = slip
        self.audit.append("recovery_slip_created", slip=slip.slip_id, cabinet=cid,
                          functions=functions, new_holder=new_holder, at=at.isoformat())
        return slip

    def evaluate_slip(self, cid: str, at: datetime,
                      new_holder: Optional[str] = None) -> RecoverySlip:
        slip = self.world.slips.get(cid)
        if slip is None:
            slip = self.create_slip(cid, BY_CABINET[cid], at, new_holder)
        if new_holder is not None:
            slip.new_holder = new_holder
        slip.notes = []
        dep_rows: List[Dict[str, Any]] = []
        all_ok = True

        for fid in slip.functions:
            a = assess(self.world, cid, fid, at)
            row = {
                "fid": fid, "fname": FUNCTIONS[fid].name, "ok": a.ok,
                "checks": [
                    {"code": ch.code, "ok": ch.ok, "detail": ch.detail,
                     "dep_kind": ch.dep_kind}
                    for ch in a.checks
                ],
                "blockers": [b.detail for b in a.blockers],
            }
            dep_rows.append(row)
            if not a.ok:
                all_ok = False
                slip.notes.extend(f"{FUNCTIONS[fid].name}：{b.code}" for b in a.blockers)

        # 当面签回：新在岗者须在本柜任一绑定席位有 face-to-face 签回记录。
        if slip.new_holder:
            cab_seats = [s for s, c in SEAT_CABINET.items() if c == cid]
            sb = None
            for seat in cab_seats:
                sb = self.world.signback_at(slip.new_holder, seat, at) or sb
            if sb is None:
                all_ok = False
                slip.notes.append(
                    f"新在岗者 {self.world.person_name(slip.new_holder)} 尚未在 {cid} 柜"
                    "当面签回停用职责")
            else:
                slip.signback_at = sb.signed_at

        # 新钥确认：本柜在 scope 功能中引用的每把钥匙都须在持钥人手中亲认。
        key_ids = sorted({
            dep.key_id
            for fid in slip.functions
            for dep in FUNCTIONS[fid].requires
            if hasattr(dep, "key_id") and dep.key_id
        })
        key_ok_all = True
        for kid in key_ids:
            key = self.world.keys.get(kid)
            if key is None:
                all_ok = False
                key_ok_all = False
                slip.notes.append(f"缺钥匙记录 {kid}")
                continue
            if slip.new_holder and key.holder != slip.new_holder:
                all_ok = False
                key_ok_all = False
                slip.notes.append(
                    f"{key.label} 当前持钥人 {self.world.person_name(key.holder)} "
                    f"不是新在岗者 {self.world.person_name(slip.new_holder)}")
            elif not key.confirmed_for(key.holder, at):
                all_ok = False
                key_ok_all = False
                slip.notes.append(
                    f"{key.label} 尚未由持钥人 {self.world.person_name(key.holder)} 亲自确认")
            else:
                slip.key_confirm_at = key.confirmed_at

        slip.dep_rows = dep_rows
        if all_ok:
            slip.status = "READY"
            slip.ready_at = at
        else:
            slip.status = "WAITING"
        return slip

    def open_slip(self, cid: str, at: datetime,
                  new_holder: Optional[str] = None) -> RecoverySlip:
        slip = self.evaluate_slip(cid, at, new_holder)
        if slip.status == "READY":
            slip.status = "OPEN"
            slip.opened_at = at
            self.audit.append("cabinet_reopened", slip=slip.slip_id, cabinet=cid,
                              at=at.isoformat(), new_holder=slip.new_holder,
                              functions=slip.functions)
        else:
            self.audit.append("cabinet_open_refused", slip=slip.slip_id, cabinet=cid,
                              at=at.isoformat(), notes=slip.notes)
        return slip

    def mark_empty_waiting(self, cid: str, at: datetime, note: str) -> RecoverySlip:
        """空柜可各等：本柜无在办委托时不抢开、不造业务。"""
        slip = self.world.slips.get(cid) or self.create_slip(cid, BY_CABINET[cid], at)
        slip.status = "IDLE"
        slip.notes.append(note)
        self.audit.append("empty_cabinet_waiting", cabinet=cid, at=at.isoformat(), note=note)
        return slip

    # ------------------------------------------------------------- 共用权限逐柜核
    def reconcile_shared(
        self,
        group: str,
        perm: str,
        at: datetime,
        new_holder: str,
    ) -> List[ReconcileRow]:
        rows: List[ReconcileRow] = []
        for fid, spec in FUNCTIONS.items():
            uses = any(
                hasattr(dep, "group") and dep.group == group and dep.perm == perm
                for dep in spec.requires
            )
            if not uses:
                continue
            cid = spec.cid
            a = assess(self.world, cid, fid, at)
            perm_checks = [
                ch for ch in a.checks
                if ch.dep_kind == "PERM" and ch.person == new_holder
            ]
            perm_ok = any(ch.ok and ch.code == "PERM_USABLE_IN_VISUAL_RANGE" for ch in perm_checks)
            roster_ok = all(ch.ok for ch in a.checks if ch.dep_kind == "ROSTER")
            key_ok = all(ch.ok for ch in a.checks if ch.dep_kind == "KEY")

            item_rows: List[Dict[str, Any]] = []
            findings: List[str] = []
            for c in self.world.commissions.values():
                if c.cabinet != cid or c.fid != fid:
                    continue
                for item in self.world.commission_for_items(c):
                    row = {
                        "commission": c.ref, "item": item.item_id, "title": item.title,
                        "location": item.location,
                        "location_label": item.location_label,
                        "marked_not_collected": item.marked_not_collected,
                        "collected": item.collected,
                        "collected_by": item.collected_by,
                    }
                    item_rows.append(row)
                    if not item.collected and item.location != cid:
                        findings.append(
                            f"{c.ref} 所需 {item.item_id} 现位于 "
                            f"{item.location_label or item.location}（应为 {cid} 柜）"
                            + ("，收件席标明尚未领走" if item.marked_not_collected else "")
                        )
            if not perm_ok:
                findings.append(
                    f"新持权人 {self.world.person_name(new_holder)} 的 {group}/{perm} "
                    "在本柜未通过目视范围/在场核验")
            for b in a.blockers:
                if b.dep_kind in {"ROSTER", "KEY", "PERM"}:
                    findings.append(f"[{b.code}] {b.detail}")

            row = ReconcileRow(
                at=at, group=group, perm=perm, new_holder=new_holder,
                cid=cid, cname=CABINETS[cid].name,
                perm_ok=perm_ok, key_ok=key_ok, roster_ok=roster_ok,
                item_rows=item_rows, ok=not findings and perm_ok and roster_ok and key_ok,
                findings=findings,
            )
            rows.append(row)
            self.world.reconciliations.append(row)
            self.audit.append(
                "shared_dependency_reconciled", group=group, perm=perm,
                at=at.isoformat(), new_holder=new_holder, cabinet=cid,
                ok=row.ok, findings=findings)
        return rows

    def verify_audit(self) -> Dict[str, Any]:
        return self.audit.verify()
