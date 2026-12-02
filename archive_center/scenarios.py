"""全部题设情景的编排与验收检查。

每个 case 返回 :class:`CaseResult`（含时间线 trace 与逐条 Check）；
``run_all()`` 供 ``python -m archive_center``、``archive_demo.py`` 与
unittest 共用。任何一条 Check 失败都会让套件 ``all_passed()`` 为 False。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import fixtures as F
from .authority import assess
from .desk import ArchiveDesk
from .impact import analyze_withdrawal
from .model import (
    RECEIPT_REFUSE,
    RECEIPT_RESUME,
    RECEIPT_RELOCATE,
    RosterEntry,
    at,
    hm,
    mdhm,
)


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class CaseResult:
    key: str
    title: str
    trace: List[str] = field(default_factory=list)
    checks: List[Check] = field(default_factory=list)
    answer: str = ""

    def check(self, name: str, passed: bool, detail: str = "") -> None:
        self.checks.append(Check(name, bool(passed), detail))

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


@dataclass
class SuiteResult:
    cases: List[CaseResult]

    @property
    def all_passed(self) -> bool:
        return all(c.passed for c in self.cases)

    def failed_checks(self) -> List[Check]:
        return [c for case in self.cases for c in case.checks if not c.passed]


def _seal_ok(desk: ArchiveDesk, receipt: Any) -> bool:
    try:
        payload = desk.sealer.verify(receipt.seal)
        return payload.get("receipt_id") == receipt.receipt_id
    except Exception:
        return False


# ===========================================================================
# 0. 开场问题：少一个临时权限员，停哪一个柜
# ===========================================================================
def case_opening_answer() -> CaseResult:
    case = CaseResult("opening", "开场问答：少一个临时权限员，应该停掉哪一个借档柜")
    desk = F.build_async_desk()
    w = desk.world

    scope = analyze_withdrawal(
        w, event_id="EV-D1-0830-DING-ABSENT", person="DING", seat="GATE_SEAT",
        at=F.T_D1_ROLLCALL, trigger="早点名临时权限员丁未到、无在场目视记录",
    )
    case.answer = scope.answer_text
    case.trace.append(f"[08:30 点名] 临时权限员 丁（DING）未到 GATE_SEAT，无在场记录。")
    case.trace.append(scope.answer_text)
    case.trace.append("")
    for line in scope.explanation_for_supervisor:
        case.trace.append(line)

    aff_fids = sorted(x["fid"] for x in scope.affected)
    case.check("直接答案是东柜 E", scope.answer_cabinet == "E",
               f"answer_cabinet={scope.answer_cabinet}")
    case.check("答案文本点名东柜", "东柜" in scope.answer_text and "停" in scope.answer_text)
    case.check("丁独占 PG_GATE，牵连东鉴真与北高值两个业务",
               aff_fids == ["E_JIANZHEN", "N_GAOFANG"], f"affected={aff_fids}")
    e_verdict = next(v for v in scope.cabinet_verdicts if v.cid == "E")
    case.check("东柜整柜唯一功能被停", e_verdict.stop_functions == ["E_JIANZHEN"]
               and e_verdict.open_functions == [])
    n_verdict = next(v for v in scope.cabinet_verdicts if v.cid == "N")
    case.check("北柜仅高值口冻结、普通借档仍开",
               n_verdict.stop_functions == ["N_GAOFANG"]
               and n_verdict.open_functions == ["N_BORROW"])
    for cid in ("W", "S"):
        v = next(v for v in scope.cabinet_verdicts if v.cid == cid)
        case.check(f"{cid} 柜不受丁缺员影响、不必停",
                   v.stop_functions == [] and bool(v.open_functions),
                   "; ".join(v.reasons))
    case.check("审计哈希链有效", desk.verify_audit()["valid"])

    # 对照形状 A：南柜辛只兼南柜一岗 → 撤岗范围仅南柜 S_BORROW。
    scope_s = analyze_withdrawal(
        w, event_id="EV-D1-0830-XIN", person="XIN", seat="S_SEAT",
        at=F.T_D1_ROLLCALL, trigger="对照：南柜保管员辛缺员（只兼一岗）")
    case.check("只兼一岗时范围仅那一柜那一业务",
               scope_s.answer_cabinet == "S"
               and sorted(x["fid"] for x in scope_s.affected) == ["S_BORROW"],
               str([(x["cid"], x["fid"]) for x in scope_s.affected]))
    case.trace.append("")
    case.trace.append("对照（只兼一岗）：若缺的是南柜保管员辛 → 仅停南柜·南柜普通借档；"
                      "西/东/北均不受影响。")

    # 对照形状 B：甲同时挂西柜保管（早班）与东柜独立核人 → 一人牵动西柜两口+东鉴真核人。
    scope_jia = analyze_withdrawal(
        w, event_id="EV-D1-0830-JIA-DUAL", person="JIA", seat="W_SEAT",
        at=F.T_D1_ROLLCALL, trigger="对照：甲若此刻撤岗（兼西柜保管与东柜独立核人）")
    jia_fids = sorted(x["fid"] for x in scope_jia.affected)
    case.check("一人兼多岗时范围覆盖其全部柜别角色",
               jia_fids == ["E_JIANZHEN", "W_BORROW", "W_JIEKU"], str(jia_fids))
    case.trace.append("对照（一人兼多岗）：甲同时是西柜早班保管员与东柜独立核人；"
                      "若他此刻撤岗，西柜借档/接库与东柜鉴真的独立核人环节同时受影响。"
                      "真实今日甲在岗，故开场触发的是丁的缺员事件。")
    return case


# ===========================================================================
# 1. 当时挂载件：甲签西柜接库 + 兼东柜核人，乙当场接两项，换钥/文件/申请齐备
# ===========================================================================
def case_handover_base() -> CaseResult:
    case = CaseResult("handover_base", "挂载件①：甲乙交接齐备，西/东两柜都可给申请人交卷")
    desk = F.build_handover_desk()
    w = desk.world
    case.trace.append("当时挂载件：甲给西柜签接库，同时为东柜作独立核人；乙当场接两项。")
    case.trace.append("两处实际换钥：KEY_W、KEY_E 均 10:02-10:06 由甲交乙并由乙亲自确认；")
    case.trace.append("当面签回：乙 10:01 签 W_SEAT、10:02 签 E_SEAT；权限组 PG_W/PG_E/PG_GATE 已签齐。")

    aw = assess(w, "W", "W_BORROW", F.T_D0_PROCESS_W, w.commissions["T-W-01"])
    case.trace.append(f"[10:12] {aw.summary()}")
    ae = assess(w, "E", "E_JIANZHEN", F.T_D0_PROCESS_E, w.commissions["T-E-01"])
    case.trace.append(f"[10:18] {ae.summary()}")
    case.check("西柜判定可办", aw.ok, aw.summary())
    case.check("东柜鉴真判定可办（乙发卷+甲独立核+丁鉴封）", ae.ok, ae.summary())
    case.check("独立核人与发卷掌席不同人",
               ae.actors.get("VERIFIER") == "JIA" and ae.actors.get("OPERATOR") == "YI")

    ow = desk.deliver("T-W-01", F.T_D0_PROCESS_W, "钱进")
    oe = desk.deliver("T-E-01", F.T_D0_PROCESS_E, "孙鉴")
    case.trace.append(f"[交卷] 西 T-W-01 → {ow['status']} {ow.get('delivery').delivery_id if ow['status']=='DELIVERED' else ''}")
    case.trace.append(f"[交卷] 东 T-E-01 → {oe['status']} {oe.get('delivery').delivery_id if oe['status']=='DELIVERED' else ''}")
    case.check("西柜申请已真正交卷", ow["status"] == "DELIVERED")
    case.check("东柜鉴真卷已真正交卷", oe["status"] == "DELIVERED")
    if oe["status"] == "DELIVERED":
        d = oe["delivery"]
        case.check("东柜交卷记录的角色为乙操作、甲核验",
                   d.operator_actors.get("OPERATOR") == "YI"
                   and d.operator_actors.get("VERIFIER") == "JIA",
                   str(d.operator_actors))
    case.check("两份实物均标记已领走",
               w.items["VOL-W-01"].collected and w.items["VOL-E-01"].collected)
    case.check("审计哈希链有效", desk.verify_audit()["valid"])

    # 旧接带系统真实链路：同一批 D0 班卷经验签磁带挂载后再读回。
    entries, joined, meta, _root = F.load_roster_via_legacy_tape(
        F.D0_DUTY_BASE, batch="B-D0-HANDOVER")
    yi_e = [e for e in entries if e.person == "YI" and e.seat == "E_SEAT"]
    joined_yi_e = [r for r in joined if r.get("person_id") == "YI" and r.get("locker_id") == "E"]
    case.check("旧系统验签挂载的班卷可读回 7 行", len(entries) == 7, f"rows={len(entries)}")
    case.check("旧系统查询端能把乙的东柜班段连到东柜柜号",
               bool(yi_e) and yi_e[0].start == at(f"{F.D0} 09:00")
               and bool(joined_yi_e) and joined_yi_e[0]["locker_number"] == "东柜 E-01",
               str(joined_yi_e[:1]))
    case.trace.append(f"[旧接带系统] duty 制品 {meta['artifact_id']}（batch={meta['batch']}）"
                      f"验签挂载；query duty 联表返回东柜柜号 {joined_yi_e[0]['locker_number']}")
    return case


# ===========================================================================
# 2. 变异一：只改实际班卷——乙够西柜资格但不在东柜时段
# ===========================================================================
def case_roster_mutation() -> CaseResult:
    case = CaseResult("roster_mutation", "变异②：只改实挂班卷——乙有东柜资格但不在东柜时段")
    desk = F.build_handover_desk(roster_variant="yi_e_late")
    w = desk.world
    case.trace.append("唯一改动：D0 实挂班卷中乙的东柜 OPERATOR 班段 09:00-17:00 → 14:00-17:00；")
    case.trace.append("乙的 Q_E_OP 资格、两处换钥、认可文件、甲核人、丁鉴封全部原样保留。")

    aw = desk.deliver("T-W-01", F.T_D0_PROCESS_W, "钱进")
    ae = desk.deliver("T-E-01", F.T_D0_PROCESS_E, "孙鉴")
    case.trace.append(f"[10:12] 西柜交卷：{aw['status']}")
    if ae["status"] == "BLOCKED":
        case.trace.append(f"[10:18] 东柜交卷被挡：{ae['assessment'].summary()}")
    case.check("西柜不受班卷变异影响、照常交卷", aw["status"] == "DELIVERED")
    case.check("东柜此刻无权发鉴真卷（BLOCKED）", ae["status"] == "BLOCKED")
    if ae["status"] == "BLOCKED":
        codes = ae["assessment"].codes()
        detail = " ".join(b.detail for b in ae["assessment"].blockers)
        case.check("阻断码为班段外 ROSTER_OUT_OF_WINDOW", "ROSTER_OUT_OF_WINDOW" in codes, str(codes))
        case.check("阻断说明点明资格在、时段不在",
                   "Q_E_OP" in detail or "14:00" in detail, detail[:200])

    rcpt = desk.issue_receipt("T-E-01", RECEIPT_REFUSE, at(f"{F.D0} 10:20"),
                              operator="林理（经营员）")
    case.trace.append(f"[10:20] 经营员 林理 出具 {rcpt.title()} {rcpt.receipt_id}，依据 {rcpt.basis_codes}")
    case.check("经营员出具具名拒办回单", rcpt.kind == RECEIPT_REFUSE
               and rcpt.issued_by.startswith("林理") and _seal_ok(desk, rcpt))
    case.check("拒办回单把班段阻断作为存档结论依据",
               "ROSTER_OUT_OF_WINDOW" in rcpt.basis_codes)
    case.check("东柜委托没有产生交付记录", not w.deliveries_for("T-E-01"))

    # 14:00 后班段覆盖：同一世界复验可办，说明阻断是“此刻时段”而非资格否定。
    a14 = assess(w, "E", "E_JIANZHEN", at(f"{F.D0} 14:05"), w.commissions["T-E-01"])
    case.trace.append(f"[14:05 复验] {a14.summary()}")
    case.check("14:05 乙进入东柜班段后东柜恢复可办", a14.ok, a14.summary())

    # 变异班卷同样经旧系统验签链路读回，证明改动的是“实际班卷”本身。
    entries, _joined, meta, _root = F.load_roster_via_legacy_tape(
        F.D0_DUTY_YI_E_LATE, batch="B-D0-MUT-ROSTER")
    yi_e = [e for e in entries if e.person == "YI" and e.seat == "E_SEAT"]
    case.check("旧系统读回的变异班卷确为 14:00 起",
               bool(yi_e) and yi_e[0].start == at(f"{F.D0} 14:00")
               and yi_e[0].end == at(f"{F.D0} 17:00"),
               f"start={yi_e[0].start if yi_e else None}")
    case.check("审计哈希链有效", desk.verify_audit()["valid"])
    return case


# ===========================================================================
# 3. 变异二：原班卷不变，仅把东柜所需实物送往另一柜，收件席标尚未领走
# ===========================================================================
def case_physical_reroute() -> CaseResult:
    case = CaseResult("physical_reroute", "变异③：原班卷不变，东柜所需实物改送另一柜并标尚未领走")
    desk = F.build_handover_desk(reroute_e_item=True)
    w = desk.world
    item = w.items["VOL-E-01"]
    case.trace.append(f"[09:45] 东柜所需实物 {item.item_id}（{item.title}）改送 "
                      f"{item.location_label}；收件席标注“尚未领走”。")
    case.check("实物件位已在西柜收件席", item.location == "W_DESK"
               and item.location_kind == "DESK")
    case.check("收件席标明尚未领走", item.marked_not_collected and not item.collected)

    aw = desk.deliver("T-W-01", F.T_D0_PROCESS_W, "钱进")
    ae = desk.deliver("T-E-01", F.T_D0_PROCESS_E, "孙鉴")
    case.check("西柜本柜实物未受影响、照常交卷", aw["status"] == "DELIVERED")
    case.check("东柜因实物不在本柜件位被挡", ae["status"] == "BLOCKED")
    if ae["status"] == "BLOCKED":
        codes = ae["assessment"].codes()
        detail = " ".join(b.detail for b in ae["assessment"].blockers)
        case.trace.append(f"[10:18] {ae['assessment'].summary()}")
        case.check("阻断码为 ITEM_WRONG_LOCATION", "ITEM_WRONG_LOCATION" in codes, str(codes))
        case.check("阻断说明带出新件位与“尚未领走”",
                   "西柜收件席" in detail and "尚未领走" in detail, detail[:220])

    rcpt = desk.issue_receipt(
        "T-E-01", RECEIPT_RELOCATE, at(f"{F.D0} 10:22"),
        operator="林理（经营员）", new_location="W_DESK",
        new_location_label="西柜收件席（代收件位）")
    case.trace.append(f"[10:22] 经营员 林理 出具 {rcpt.title()} {rcpt.receipt_id} → "
                      f"{rcpt.new_location_label}")
    case.check("出具具名改变地点回单且封条可验",
               rcpt.kind == RECEIPT_RELOCATE and rcpt.new_location == "W_DESK"
               and _seal_ok(desk, rcpt))
    case.check("东柜委托仍未交付、实物仍未被领走",
               not w.deliveries_for("T-E-01") and not item.collected)
    case.check("审计哈希链有效", desk.verify_audit()["valid"])
    return case


# ===========================================================================
# 4. 主批处理：只有西柜换到班人；东柜共享依赖当天下午才恢复
# ===========================================================================
def case_async_batch() -> CaseResult:
    case = CaseResult("async_batch", "主批委托 B-1201：西柜换人即开，东柜共享依赖晚恢复")
    desk = F.build_async_desk()
    w = desk.world
    F.add_async_commissions(desk)
    case.trace.append("[08:45] 接件台登记 6 条委托（含吴岸同一案卷 AJ-...-05 的西/东两条线），")
    case.trace.append("        均存客户案卷、期限、现场件位与交付状态；东柜委托带预约开放说明。")

    # ---- 西柜换人（09:05-09:15）----
    desk.audit.append("custody_handover_signed", person="JIA", cabinet="W",
                      at=at(f"{F.D1} 09:05").isoformat(), document="西柜接库单（新柜单）")
    desk.sign_back("YI", "W_SEAT", "西柜保管员接岗（新柜单 GD-1201-W）",
                   at(f"{F.D1} 09:08"))
    desk.record_presence("YI", "W_SEAT", at(f"{F.D1} 09:00"), at(f"{F.D1} 18:00"))
    desk.transfer_key("KEY_W", "YI", at(f"{F.D1} 09:10"))
    desk.confirm_key("KEY_W", "YI", F.T_D1_W_HANDOVER_DONE)
    slip_w = desk.evaluate_slip("W", F.T_D1_W_HANDOVER_DONE, new_holder="YI")
    case.trace.append(f"[09:12] 西柜恢复联 {slip_w.slip_id} 评估：status={slip_w.status}，"
                      f"就绪时刻={hm(slip_w.ready_at) if slip_w.ready_at else None}")
    case.check("西柜恢复联在新钥亲认+依赖齐后就绪", slip_w.status == "READY")
    opened_w = desk.open_slip("W", F.T_D1_W_OPEN, new_holder="YI")
    case.check("西柜 09:15 开柜", opened_w.status == "OPEN"
               and opened_w.opened_at == F.T_D1_W_OPEN)
    desk.mark_empty_waiting("S", F.T_D1_W_OPEN, "南柜今日无在办委托，空柜可各等，不抢开")

    r1 = desk.deliver("W-1201-01", F.T_D1_W_DELIVER_1, "赵河")
    r2 = desk.deliver("W-1201-02", F.T_D1_W_DELIVER_2, "钱岚")
    r5 = desk.deliver("W-1201-05", F.T_D1_W_DELIVER_5, "吴岸")
    case.trace.append("[09:20/09:25/09:27] 西柜三条委托依次真交卷：赵河、钱岚、吴岸（西线）。")
    case.check("西柜三卷全部实际交付",
               all(r["status"] == "DELIVERED" for r in (r1, r2, r5)))
    case.check("西柜首交时点 09:20",
               r1["delivery"].delivered_at == F.T_D1_W_DELIVER_1)

    # ---- 东柜上午：共享权限依赖（丁）不可用 ----
    slip_e = desk.evaluate_slip("E", F.T_D1_E_BLOCKED)
    gate_block = [n for n in slip_e.notes if "PG_GATE" in n or "PERM" in n]
    case.trace.append(f"[09:30] 东柜恢复联评估：status={slip_e.status}；"
                      f"缺口：{'; '.join(slip_e.notes) or '无'}")
    case.check("东柜上午恢复联不就绪", slip_e.status == "WAITING")
    case.check("缺口定位到共用鉴封权限持权人不在目视范围",
               _e_has_code(slip_e, "PERM_HOLDER_ABSENT"),
               "; ".join(slip_e.notes))
    for ref in ("E-1201-03", "E-1201-04", "E-1201-05"):
        rcpt = desk.issue_receipt(ref, RECEIPT_REFUSE, F.T_D1_E_REFUSE)
        case.check(f"{ref} 上午出具具名拒办回单且签章有效",
                   rcpt.kind == RECEIPT_REFUSE and _seal_ok(desk, rcpt)
                   and "预约" in rcpt.reason, rcpt.reason[:120])
    blocked_am = desk.process_pending(at(f"{F.D1} 09:36"))
    e_am = [o for o in blocked_am if o["ref"].startswith("E-")]
    case.check("上午批量处理时东柜三条全部 BLOCKED、无假交付",
               len(e_am) == 3 and all(o["status"] == "BLOCKED" for o in e_am))
    a_note = assess(w, "E", "E_JIANZHEN", at(f"{F.D1} 09:30"), w.commissions["E-1201-03"])
    case.check("预约开放说明不构成此刻营业授权",
               w.commissions["E-1201-03"].appointment_open_note
               and not a_note.ok and "PERM_HOLDER_ABSENT" in a_note.codes())

    # ---- 14:20 共享依赖恢复：丙当面签回接掌 PG_GATE ----
    desk.mount_roster([RosterEntry(
        person="BING", seat="GATE_SEAT", role="TEMP_PERM", qual="Q_GATE_SEAL",
        start=at(f"{F.D1} 14:20"), end=at(f"{F.D1} 18:00"),
        mounted_at=at(f"{F.D1} 14:15"), cabinet="GATE")],
        note="新柜单：丙 14:20 起接馆域共用临时鉴封席")
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="BING", seat="GATE_SEAT",
                    valid_from=F.T_D1_GATE_RECOVER, valid_to=at(f"{F.D1} 18:00"),
                    signed_at=at(f"{F.D1} 14:10"), visual_zones=("E", "N"))
    desk.sign_back("BING", "GATE_SEAT", "临时权限员接掌 PG_GATE（当面签回）",
                   at(f"{F.D1} 14:18"))
    desk.record_presence("BING", "GATE_SEAT", F.T_D1_GATE_RECOVER, at(f"{F.D1} 18:00"))
    rows = desk.reconcile_shared("PG_GATE", "P_GATE_SEAL", F.T_D1_GATE_RECOVER, "BING")
    by_cid = {r.cid: r for r in rows}
    case.trace.append("[14:20] 共享依赖恢复：丙签权+当面签回+目视就位；逐柜核去向：")
    for r in rows:
        case.trace.append(f"        - {r.cname}: perm_ok={r.perm_ok} roster_ok={r.roster_ok} "
                          f"key_ok={r.key_ok} ok={r.ok}；核到实物 {len(r.item_rows)} 件")
    case.check("共用权限换人后 E/N 两柜逐柜核验均通过",
               set(by_cid) == {"E", "N"} and all(r.ok for r in rows),
               "; ".join(f"{r.cid}:{r.findings}" for r in rows))
    case.check("东柜核到 3 件在柜未领实物",
               len(by_cid["E"].item_rows) == 3
               and all(not i["collected"] and i["location"] == "E" for i in by_cid["E"].item_rows))

    slip_e2 = desk.evaluate_slip("E", at(f"{F.D1} 14:22"))
    case.check("东柜依赖齐后恢复联 READY", slip_e2.status == "READY", str(slip_e2.notes))
    opened_e = desk.open_slip("E", F.T_D1_E_OPEN)
    case.check("东柜 14:25 才开柜（晚于西柜 09:15）",
               opened_e.status == "OPEN" and opened_e.opened_at == F.T_D1_E_OPEN)
    for ref in ("E-1201-03", "E-1201-04", "E-1201-05"):
        rcpt = desk.issue_receipt(ref, RECEIPT_RESUME, F.T_D1_E_RESUME)
        case.check(f"{ref} 恢复后出具具名恢复回单", rcpt.kind == RECEIPT_RESUME
                   and _seal_ok(desk, rcpt))

    d3 = desk.deliver("E-1201-03", F.T_D1_E_DELIVER_3, "孙衡")
    d4 = desk.deliver("E-1201-04", F.T_D1_E_DELIVER_4, "周明")
    d5 = desk.deliver("E-1201-05", F.T_D1_E_DELIVER_5, "吴岸")
    case.trace.append("[14:35/14:40/14:45] 东柜三条鉴真卷交付：孙衡（已过 12:00 期限）、周明、吴岸（东线已于 09:27 先交）。")
    case.check("东柜三卷下午真正交付",
               all(d["status"] == "DELIVERED" for d in (d3, d4, d5)))
    case.check("孙衡件因共享依赖晚恢复而逾期（14:35 > 12:00）",
               d3["delivery"].late is True and d3["delivery"].deadline == at(f"{F.D1} 12:00"))
    case.check("周明、吴岸件在各自期限内",
               d4["delivery"].late is False and d5["delivery"].late is False)
    case.check("吴岸跨柜案卷西先东后、整条案卷 14:45 才齐",
               w.deliveries_for("W-1201-05")[0].delivered_at == F.T_D1_W_DELIVER_5
               and w.deliveries_for("E-1201-05")[0].delivered_at == F.T_D1_E_DELIVER_5)

    # ---- 恢复后重跑：已放出的卷不重交 ----
    reprocess = desk.process_pending(F.T_D1_REPROCESS)
    again_w = desk.deliver("W-1201-01", at(f"{F.D1} 15:05"), "赵河")
    again_e = desk.deliver("E-1201-03", at(f"{F.D1} 15:06"), "孙衡")
    case.check("重跑批处理不产生新交付", reprocess == [])
    case.check("已交西卷重复请求返回 ALREADY_DELIVERED 且原单不变",
               again_w["status"] == "ALREADY_DELIVERED"
               and again_w["delivery"].delivery_id == w.deliveries_for("W-1201-01")[0].delivery_id)
    case.check("已交东卷不因恢复而重交",
               again_e["status"] == "ALREADY_DELIVERED"
               and len(w.deliveries_for("E-1201-03")) == 1)
    case.check("全批交付总数恰为 6（西3东3）", len(w.deliveries) == 6,
               f"deliveries={len(w.deliveries)}")
    case.check("拒办回单 3 张、恢复回单 3 张均留痕",
               len(w.receipt_for("E-1201-03")) == 2
               and sum(1 for r in w.receipts if r.kind == RECEIPT_REFUSE) == 3
               and sum(1 for r in w.receipts if r.kind == RECEIPT_RESUME) == 3)
    chain = desk.verify_audit()
    case.check("审计哈希链有效", chain["valid"], str(chain))
    case.trace.append(f"[影响] 西柜开柜 {hm(F.T_D1_W_OPEN)}，东柜开柜 {hm(F.T_D1_E_OPEN)}，"
                      f"不同步间隔 5 小时 10 分；孙衡件逾期；吴岸案卷分两次交付；"
                      f"上午拒办回单与下午恢复回单均保留在账。")
    return case


def _e_has_code(slip: Any, code: str) -> bool:
    for row in slip.dep_rows:
        for ch in row["checks"]:
            if ch["code"] == code:
                return True
    return False


# ===========================================================================
# 5. 新柜单演示：部分席早到
# ===========================================================================
def case_partial_early() -> CaseResult:
    case = CaseResult("partial_early", "新柜单演示④：部分席早到——齐备的西柜先开，早到的东席等班段")
    desk = F.build_partial_early_desk()
    w = desk.world
    D2 = F.D2

    # 西柜：己 07:32 当面签回，07:33 换钥，07:38 亲认 → 07:40 开。
    desk.sign_back("JI", "W_SEAT", "西柜早班保管员接岗（柜单 GD-1202-01）", at(f"{D2} 07:32"))
    desk.transfer_key("KEY_W", "JI", at(f"{D2} 07:33"))
    desk.confirm_key("KEY_W", "JI", at(f"{D2} 07:38"))
    sw = desk.evaluate_slip("W", at(f"{D2} 07:38"), new_holder="JI")
    case.check("西柜早班依赖齐备（柜单班段 07:30 起）", sw.status == "READY", str(sw.notes))
    ow = desk.open_slip("W", at(f"{D2} 07:40"), new_holder="JI")
    rw = desk.deliver("W2-01", at(f"{D2} 07:45"), "白露")
    case.check("西柜 07:40 早开并于 07:45 交卷",
               ow.opened_at == at(f"{D2} 07:40") and rw["status"] == "DELIVERED"
               and not rw["delivery"].late)
    case.trace.append("[07:40] 西柜（己，柜单早班段 07:30）恢复联就绪先开；07:45 交白露卷。")

    # 东柜：壬 07:45 早到、07:48 签回、07:50 换钥但未亲认，班段/核人/鉴封都 08:00 起。
    desk.record_presence("REN", "E_SEAT", at(f"{D2} 07:45"), at(f"{D2} 16:00"))
    desk.sign_back("REN", "E_SEAT", "东柜发卷掌席接岗（提前到岗）", at(f"{D2} 07:48"))
    desk.transfer_key("KEY_E", "REN", at(f"{D2} 07:50"))
    se_early = desk.open_slip("E", at(f"{D2} 07:50"), new_holder="REN")
    case.check("东柜 07:50 虽人早到+预约称 07:45 开放，仍不得开",
               se_early.status == "WAITING" and w.slips["E"].opened_at is None,
               str(se_early.notes))
    re_early = desk.deliver("E2-01", at(f"{D2} 07:52"), "青松")
    case.check("07:52 东柜委托被挡（班段外）",
               re_early["status"] == "BLOCKED"
               and "ROSTER_OUT_OF_WINDOW" in re_early["assessment"].codes())
    case.trace.append("[07:50] 东柜尝试开柜被拒：壬的东柜班段 08:00 才开始，"
                      "甲核人、丙鉴封班段同为 08:00，新钥尚未亲认；预约 07:45 说明无效。")

    # 08:02 新钥亲认，08:03 开柜交卷。
    desk.confirm_key("KEY_E", "REN", at(f"{D2} 08:02"))
    se = desk.evaluate_slip("E", at(f"{D2} 08:02"), new_holder="REN")
    case.check("08:02 东柜全部依赖齐", se.status == "READY", str(se.notes))
    oe = desk.open_slip("E", at(f"{D2} 08:03"), new_holder="REN")
    re = desk.deliver("E2-01", at(f"{D2} 08:08"), "青松")
    case.check("东柜 08:03 才开、08:08 交卷且未逾期",
               oe.opened_at == at(f"{D2} 08:03") and re["status"] == "DELIVERED"
               and not re["delivery"].late)
    case.check("开柜时点顺序：西 07:40 早于东 08:03",
               w.slips["W"].opened_at < w.slips["E"].opened_at)
    case.check("审计哈希链有效", desk.verify_audit()["valid"])
    return case


# ===========================================================================
# 6. 同一依赖换人两次 + 共用权限逐柜核去向（含一处件位异常只挡一柜）
# ===========================================================================
def case_dependency_twice() -> CaseResult:
    case = CaseResult("dep_twice", "新柜单演示⑤：PG_GATE 同一依赖换人两次，逐柜核去向")
    desk = F.build_twice_desk()
    w = desk.world

    r0 = desk.reconcile_shared("PG_GATE", "P_GATE_SEAL", at(f"{F.D1} 15:00"), "DING")
    case.check("基线：丁持权时 E/N 两柜核验通过", all(r.ok for r in r0))
    d1 = desk.deliver("E-T2-1", at(f"{F.D1} 15:05"), "秦朗")
    d2 = desk.deliver("N-T2-1", at(f"{F.D1} 15:08"), "沈渡")
    case.check("首轮 E/N 委托均真交卷", d1["status"] == "DELIVERED" and d2["status"] == "DELIVERED")

    # ---- 第一次换人：丁 → 丙（15:10-15:20）----
    desk.close_grant("PG_GATE", "P_GATE_SEAL", "DING", at(f"{F.D1} 15:15"),
                     at(f"{F.D1} 15:10"), reason="临时权限员第一次撤换")
    desk.end_presence("DING", "GATE_SEAT", at(f"{F.D1} 15:15"))
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="BING", seat="GATE_SEAT",
                    valid_from=at(f"{F.D1} 15:15"), valid_to=at(f"{F.D1} 18:00"),
                    signed_at=at(f"{F.D1} 15:10"), visual_zones=("E", "N"))
    desk.mount_roster([RosterEntry(
        person="BING", seat="GATE_SEAT", role="TEMP_PERM", qual="Q_GATE_SEAL",
        start=at(f"{F.D1} 15:15"), end=at(f"{F.D1} 18:00"),
        mounted_at=at(f"{F.D1} 15:12"), cabinet="GATE")], note="同一依赖第一次换人班行")
    desk.transfer_key("KEY_GATE", "BING", at(f"{F.D1} 15:12"))
    desk.confirm_key("KEY_GATE", "BING", at(f"{F.D1} 15:16"))
    desk.sign_back("BING", "GATE_SEAT", "PG_GATE 第一次接掌", at(f"{F.D1} 15:14"))
    desk.record_presence("BING", "GATE_SEAT", at(f"{F.D1} 15:15"), at(f"{F.D1} 18:00"))
    r1 = desk.reconcile_shared("PG_GATE", "P_GATE_SEAL", at(f"{F.D1} 15:20"), "BING")
    case.check("第一次换人后 E/N 逐柜核去向均通过（丙）",
               {r.cid for r in r1} == {"E", "N"} and all(r.ok for r in r1),
               "; ".join(f"{r.cid}:{r.findings}" for r in r1))

    desk.add_item("VOL-E-T2-2", "AJ-2026-1201-T2E2", "东柜鉴真卷·许岚（换人后新委托）",
                  "E", "CABINET", "东柜件位")
    desk.add_commission(ref="E-T2-2", client="许岚", case_ref="AJ-2026-1201-T2E2",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E-T2-2"],
                        applied_at=at(f"{F.D1} 15:25"), deadline=at(f"{F.D1} 18:00"),
                        batch_ref="DRILL-T2")
    d3 = desk.deliver("E-T2-2", at(f"{F.D1} 15:30"), "许岚")
    case.check("第一次换人后东柜新委托按丙的权限交卷",
               d3["status"] == "DELIVERED"
               and d3["assessment"].actors.get("perm:P_GATE_SEAL") == "BING")

    # ---- 第二次换人：丙 → 戊（16:15-16:30），并制造 N 柜实物误送 ----
    desk.add_item("VOL-N-T2-2", "AJ-2026-1201-T2N2", "北柜高值件·何舟（第二轮）",
                  "N", "CABINET", "北柜件位")
    desk.add_commission(ref="N-T2-2", client="何舟", case_ref="AJ-2026-1201-T2N2",
                        cabinet="N", fid="N_GAOFANG", item_ids=["VOL-N-T2-2"],
                        applied_at=at(f"{F.D1} 16:25"), deadline=at(f"{F.D1} 18:00"),
                        batch_ref="DRILL-T2")
    desk.move_item("VOL-N-T2-2", "E", "CABINET", "东柜件位（跨柜误送）",
                  at(f"{F.D1} 16:28"))
    desk.close_grant("PG_GATE", "P_GATE_SEAL", "BING", at(f"{F.D1} 16:25"),
                     at(f"{F.D1} 16:20"), reason="临时权限员第二次撤换")
    desk.end_presence("BING", "GATE_SEAT", at(f"{F.D1} 16:25"))
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="WU", seat="GATE_SEAT",
                    valid_from=at(f"{F.D1} 16:25"), valid_to=at(f"{F.D1} 18:00"),
                    signed_at=at(f"{F.D1} 16:20"), visual_zones=("E", "N"))
    desk.mount_roster([RosterEntry(
        person="WU", seat="GATE_SEAT", role="TEMP_PERM", qual="Q_GATE_SEAL",
        start=at(f"{F.D1} 16:25"), end=at(f"{F.D1} 18:00"),
        mounted_at=at(f"{F.D1} 16:22"), cabinet="GATE")], note="同一依赖第二次换人班行")
    desk.transfer_key("KEY_GATE", "WU", at(f"{F.D1} 16:20"))
    desk.confirm_key("KEY_GATE", "WU", at(f"{F.D1} 16:26"))
    desk.sign_back("WU", "GATE_SEAT", "PG_GATE 第二次接掌", at(f"{F.D1} 16:22"))
    desk.record_presence("WU", "GATE_SEAT", at(f"{F.D1} 16:25"), at(f"{F.D1} 18:00"))

    r2 = desk.reconcile_shared("PG_GATE", "P_GATE_SEAL", at(f"{F.D1} 16:30"), "WU")
    rb = {r.cid: r for r in r2}
    case.trace.append("[16:30] 第二次换人后逐柜核去向：")
    for r in r2:
        case.trace.append(f"        - {r.cname} ok={r.ok} findings={r.findings}")
    case.check("第二次换人后东柜仍核验通过（不受北柜误送牵连）",
               rb["E"].ok and rb["E"].perm_ok)
    case.check("北柜因本柜实物被误送东柜而核验不通过、只挡北柜",
               (not rb["N"].ok)
               and any("VOL-N-T2-2" in f and "东柜" in f for f in rb["N"].findings),
               str(rb["N"].findings))

    # 纠正件位后重新逐柜核。
    desk.move_item("VOL-N-T2-2", "N", "CABINET", "北柜件位（归位）", at(f"{F.D1} 16:40"))
    r3 = desk.reconcile_shared("PG_GATE", "P_GATE_SEAL", at(f"{F.D1} 16:45"), "WU")
    rb3 = {r.cid: r for r in r3}
    case.check("件位归位后 E/N 再次逐柜核验通过", all(r.ok for r in r3),
               "; ".join(f"{r.cid}:{r.findings}" for r in r3))
    d4 = desk.deliver("N-T2-2", at(f"{F.D1} 16:50"), "何舟")
    case.check("北柜第二轮委托归位后交卷", d4["status"] == "DELIVERED")

    again = desk.deliver("E-T2-1", at(f"{F.D1} 17:00"), "秦朗")
    case.check("演练中已交卷不重交", again["status"] == "ALREADY_DELIVERED")
    gate_transfers = [e for e in desk.audit.events("key_transferred")
                      if e.get("key") == "KEY_GATE"]
    case.check("同一依赖恰好换人两次（KEY_GATE 两次交接）", len(gate_transfers) == 2,
               f"transfers={len(gate_transfers)}")
    case.check("四轮逐柜核验共 8 行（基线/首次换人/二次异常/归位复验，每轮 E/N 各一行）",
               len(w.reconciliations) == 8,
               f"rows={len(w.reconciliations)}")
    case.check("四次委托各只交付一次", len(w.deliveries) == 4
               and len({d.commission_ref for d in w.deliveries}) == 4)
    case.check("审计哈希链有效", desk.verify_audit()["valid"])
    return case


# ===========================================================================
# 7. 时间边界：次日补录名单不改变昨天的撤岗范围
# ===========================================================================
def case_yesterday_supplement() -> CaseResult:
    case = CaseResult("yesterday_supplement", "时间边界⑥：次日补录名单不回溯改变昨天撤岗范围")
    desk = F.build_handover_desk()
    w = desk.world

    scope1 = analyze_withdrawal(
        w, event_id="EV-D0-1500-DING", person="DING", seat="GATE_SEAT",
        at=F.T_D0_WITHDRAW, trigger="昨天 15:00 临时权限员丁提前撤岗",
        mounted_by=F.T_D0_WITHDRAW)
    desk.audit.append("withdrawal_scope_recorded", scope_id=scope1.event_id,
                      at=F.T_D0_WITHDRAW.isoformat(),
                      answer=scope1.answer_cabinet,
                      affected=sorted(x["fid"] for x in scope1.affected))
    case.check("昨天 15:00 官方范围：停东柜鉴真、冻北高值",
               scope1.answer_cabinet == "E"
               and sorted(x["fid"] for x in scope1.affected) == ["E_JIANZHEN", "N_GAOFANG"])

    # 次日 08:00 补录名单：声称丙接昨天 15:00-18:00 的临时权限班。
    supp = RosterEntry(
        person="BING", seat="GATE_SEAT", role="TEMP_PERM", qual="Q_GATE_SEAL",
        start=at(f"{F.D0} 15:00"), end=at(f"{F.D0} 18:00"),
        mounted_at=at(f"{F.D1} 08:00"), cabinet="GATE")
    desk.mount_roster([supp], note="次日补录名单（回溯登记昨天下午丙的班）")
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="BING", seat="GATE_SEAT",
                    valid_from=at(f"{F.D0} 15:00"), valid_to=at(f"{F.D0} 18:00"),
                    signed_at=at(f"{F.D1} 08:00"), visual_zones=("E", "N"))

    visible_cutoff = [e.person for e in w.roster_at(
        F.T_D0_WITHDRAW, seat="GATE_SEAT", mounted_by=F.T_D0_WITHDRAW)]
    visible_now = [e.person for e in w.roster_at(F.T_D0_WITHDRAW, seat="GATE_SEAT")]
    case.check("按昨天时刻的知识边界只见丁的实挂行", visible_cutoff == ["DING"],
               str(visible_cutoff))
    case.check("不加时间边界时补录行确实出现在班册里",
               set(visible_now) == {"DING", "BING"}, str(visible_now))

    scope2 = analyze_withdrawal(
        w, event_id="EV-D0-1500-DING-RERUN", person="DING", seat="GATE_SEAT",
        at=F.T_D0_WITHDRAW, trigger="补录后按原时刻重算（仍带挂载边界）",
        mounted_by=F.T_D0_WITHDRAW)
    case.check("补录后按原边界重算，范围与昨天一致",
               scope2.answer_cabinet == "E"
               and sorted(x["fid"] for x in scope2.affected) == ["E_JIANZHEN", "N_GAOFANG"])
    recorded = w.withdrawal_scopes[0]
    case.check("已记录的昨天撤岗范围不被补录改写",
               recorded.event_id == scope1.event_id
               and recorded.answer_cabinet == "E"
               and sorted(x["fid"] for x in recorded.affected) == ["E_JIANZHEN", "N_GAOFANG"])
    case.trace.append("[次日 08:00] 补录班行 mounted_at=2026-12-01 08:00；")
    case.trace.append("        历史撤岗判定的知识边界是 2026-11-30 15:00，补录行不可见；")
    case.trace.append("        昨天的范围记录保持【东柜停鉴真、北柜高值口冻】不变。")
    case.check("审计哈希链有效", desk.verify_audit()["valid"])
    return case


def run_all() -> SuiteResult:
    cases = [
        case_opening_answer(),
        case_handover_base(),
        case_roster_mutation(),
        case_physical_reroute(),
        case_async_batch(),
        case_partial_early(),
        case_dependency_twice(),
        case_yesterday_supplement(),
    ]
    return SuiteResult(cases=cases)
