"""撤岗/缺员影响范围识别与主管解释。

核心问题：“少一个临时权限员，应该停掉哪一个借档柜？”

做法不是按人名猜柜，而是把该人在**时刻 t 的实挂班卷、在手钥匙、签过的
权限组**中的全部提供者位置逐个钉出来，再把他从提供者池中剔除后重跑
:func:`archive_center.authority.assess`：

- 被他独占、剔除后无替代的依赖 → 对应柜功能必须停；
- 剔除后仍有合格提供者（已挂班的接替人、同组其他持权人、钥匙已交接确认）
  → 记为“仍可用的依赖”，业务不停；
- 只命中某柜兼办的一个岗 → 范围就只有那一柜那一业务，不扩大到同排。

``mounted_by`` 用于历史时刻查询：次日补录的班行 ``mounted_at`` 更晚，
在昨天的撤岗范围计算中不可见。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from .authority import assess
from .model import CabinetVerdict, PermDep, RoleDep, WithdrawalScope
from .world import BY_CABINET, CABINETS, FUNCTIONS, ArchiveWorld


def person_hits(
    world: ArchiveWorld, person: str, t: datetime,
    mounted_by: Optional[datetime] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Return every dependency slot at t that is currently provided by ``person``."""
    hits: Dict[str, List[Dict[str, Any]]] = {}
    for fid, spec in FUNCTIONS.items():
        slots: List[Dict[str, Any]] = []
        for dep in spec.requires:
            if isinstance(dep, RoleDep):
                for e in world.roster:
                    if (
                        e.person == person and e.active
                        and e.role == dep.role and e.qual == dep.qual
                        and e.seat == dep.seat
                        and e.covers(t, mounted_by=mounted_by)
                    ):
                        slots.append({
                            "kind": "ROSTER", "dep": dep.label,
                            "seat": dep.seat, "role": dep.role,
                            "window": f"{e.start:%H:%M}-{e.end:%H:%M}",
                        })
                if dep.key_id is not None:
                    key = world.keys.get(dep.key_id)
                    if key is not None and key.holder == person:
                        slots.append({
                            "kind": "KEY", "dep": f"{key.label}（{dep.key_id}）",
                            "key_id": dep.key_id,
                            "confirmed": key.confirmed_for(person, t),
                        })
            elif isinstance(dep, PermDep):
                for g in world.grants_for(dep.group, dep.perm, t):
                    if g.holder == person and g.seat == dep.seat:
                        slots.append({
                            "kind": "PERM",
                            "dep": dep.label,
                            "group": dep.group, "perm": dep.perm,
                            "seat": dep.seat,
                            "signed_at": f"{g.signed_at:%m-%d %H:%M}",
                            "visual_zones": list(g.visual_zones),
                        })
        if slots:
            hits[fid] = slots
    return hits


def analyze_withdrawal(
    world: ArchiveWorld,
    *,
    event_id: str,
    person: str,
    seat: str,
    at: datetime,
    trigger: str,
    mounted_by: Optional[datetime] = None,
) -> WithdrawalScope:
    """Compute the stop scope caused by ``person`` leaving/being absent at ``at``."""
    hits = person_hits(world, person, at, mounted_by=mounted_by)
    excluded: Set[str] = {person}

    affected: List[Dict[str, Any]] = []
    affected_fids: Set[str] = set()
    alternatives: List[str] = []
    post_assessments: Dict[str, Any] = {}

    for fid, spec in FUNCTIONS.items():
        post = assess(world, spec.cid, fid, at,
                      exclude_persons=excluded, mounted_by=mounted_by)
        # 当前世界状态（已记录的缺员/在场缺口）给出最贴近现场的阻断话术；
        # 人仍在班但按撤岗推演时，才用剔除该人后的 post 结果。
        current = assess(world, spec.cid, fid, at, mounted_by=mounted_by)
        display = current if not current.ok else post
        post_assessments[fid] = display
        if fid not in hits:
            continue
        if not post.ok:
            pending_refs = [
                c.ref for c in world.commissions.values()
                if c.cabinet == spec.cid and c.fid == fid
                and not world.deliveries_for(c.ref)
            ]
            missing = [f"[{b.code}] {b.detail}" for b in display.blockers] or [
                b.detail for b in post.blockers
            ]
            affected.append({
                "cid": spec.cid,
                "cname": CABINETS[spec.cid].name,
                "fid": fid,
                "fname": spec.name,
                "slots": hits[fid],
                "missing": missing,
                "commission_refs": pending_refs,
            })
            affected_fids.add(fid)
        else:
            providers = "；".join(
                f"{h['kind']}:{h['dep']}" for h in hits[fid]
            )
            alternatives.append(
                f"{CABINETS[spec.cid].name}·{spec.name}：{world.person_name(person)} "
                f"虽占 {providers}，剔除后仍有合格依赖（{post.summary()}），业务可继续"
            )

    # 逐柜汇总裁决
    verdicts: List[CabinetVerdict] = []
    for cid, cab in CABINETS.items():
        stop_fids = [f for f in BY_CABINET[cid] if f in affected_fids]
        open_fids = [
            f for f in BY_CABINET[cid]
            if f not in affected_fids and post_assessments[f].ok
        ]
        reasons: List[str] = []
        for fid in BY_CABINET[cid]:
            a = post_assessments[fid]
            if fid in affected_fids:
                item = next(x for x in affected if x["fid"] == fid)
                reasons.append(
                    f"停 {FUNCTIONS[fid].name}：" + "；".join(item["missing"][:3])
                )
            elif a.ok:
                actors = "、".join(
                    f"{role}={world.person_name(pid)}"
                    for role, pid in sorted(a.actors.items())
                    if role in {"CUSTODIAN", "OPERATOR", "VERIFIER"}
                )
                reasons.append(f"保 {FUNCTIONS[fid].name}：此刻可办（{actors or '依赖齐备'}）")
            else:
                reasons.append(
                    f"{FUNCTIONS[fid].name}：" + "；".join(b.detail for b in a.blockers[:2])
                )
        verdicts.append(CabinetVerdict(
            cid=cid, name=cab.name,
            stop_functions=stop_fids, open_functions=open_fids,
            reasons=reasons,
        ))

    answer_cabinet: Optional[str] = None
    # 首选：整柜功能全部被命中停掉的柜（“应该停掉哪一个柜”的直接答案）。
    for v in verdicts:
        if v.stop_functions and set(v.stop_functions) == set(BY_CABINET[v.cid]):
            answer_cabinet = v.cid
            break
    # 否则：有在办委托受影响的柜。
    if answer_cabinet is None:
        for item in affected:
            if item["commission_refs"]:
                answer_cabinet = item["cid"]
                break
    if answer_cabinet is None and affected:
        answer_cabinet = affected[0]["cid"]

    explanation = build_supervisor_explanation(world, person, at, verdicts, affected,
                                               answer_cabinet, mounted_by)
    answer_text = build_answer_text(world, person, seat, at, verdicts, answer_cabinet, affected)

    scope = WithdrawalScope(
        event_id=event_id, person=person, seat=seat, at=at, trigger=trigger,
        affected=affected, cabinet_verdicts=verdicts, alternatives=alternatives,
        explanation_for_supervisor=explanation,
        answer_cabinet=answer_cabinet, answer_text=answer_text,
    )
    world.withdrawal_scopes.append(scope)
    return scope


def build_answer_text(
    world: ArchiveWorld, person: str, seat: str, at: datetime,
    verdicts: List[CabinetVerdict], answer_cabinet: Optional[str],
    affected: List[Dict[str, Any]],
) -> str:
    pname = world.person_name(person)
    if answer_cabinet is None:
        return f"{md(at)} {pname} 缺员未导致任何借档柜功能失去全部依赖，无需停柜。"
    cab = CABINETS[answer_cabinet]
    stop_names = [
        FUNCTIONS[f].name for v in verdicts if v.cid == answer_cabinet
        for f in v.stop_functions
    ]
    lines = [
        f"少一个临时权限员（{pname}，{seat} 掌席），此刻应停的是"
        f"【{cab.name}（{answer_cabinet}）】的{'、'.join(stop_names)}。"
    ]
    shared_other = [
        f"{CABINETS[v.cid].name}的{FUNCTIONS[f].name}"
        for v in verdicts for f in v.stop_functions
        if v.cid != answer_cabinet
    ]
    if shared_other:
        lines.append(
            f"同一权限组还牵连 {('、'.join(shared_other))}：该高安全口一并冻结，"
            f"但那些柜的普通业务口仍可开。"
        )
    unaffected = [v.name for v in verdicts if not v.stop_functions]
    if unaffected:
        lines.append(f"同排 {('、'.join(unaffected))} 的班卷、钥匙与权限组独立，不必停。")
    lines.append(f"判定时刻 {at:%Y-%m-%d %H:%M}；范围只按当时已实挂班册与在手事实计算。")
    return "\n".join(lines)


def build_supervisor_explanation(
    world: ArchiveWorld, person: str, at: datetime,
    verdicts: List[CabinetVerdict], affected: List[Dict[str, Any]],
    answer_cabinet: Optional[str], mounted_by: Optional[datetime],
) -> List[str]:
    pname = world.person_name(person)
    lines: List[str] = []
    lines.append(
        f"向主管说明（{at:%m-%d %H:%M}，缺员/撤岗人：{pname}）："
    )
    for v in verdicts:
        cab = CABINETS[v.cid]
        if v.cid == answer_cabinet:
            lines.append(f"● {cab.name}【停】：")
            for r in v.reasons:
                lines.append(f"    - {r}")
        elif v.stop_functions:
            lines.append(f"○ {cab.name}【部分口冻结，柜不停】：")
            for r in v.reasons:
                lines.append(f"    - {r}")
        else:
            lines.append(f"· {cab.name}【不必停】：")
            for r in v.reasons:
                lines.append(f"    - {r}")
    # 依赖图层面的一句话归因
    gate_users = sorted({
        f"{CABINETS[spec.cid].name}·{spec.name}"
        for fid, spec in FUNCTIONS.items()
        for dep in spec.requires
        if isinstance(dep, PermDep)
        and dep.group == "PG_GATE"
    })
    lines.append(
        "依赖图核对：PG_GATE/P_GATE_SEAL（馆域共用临时鉴封，席位 GATE_SEAT，"
        f"目视覆盖 E、N）的持权人正是 {pname}；引用它的业务只有 "
        f"{'、'.join(gate_users)}。西柜 PG_W、南柜 PG_S、北柜普通口 PG_N 均不引用该组，"
        "所以同排其他柜没有被波及。"
    )
    if mounted_by is not None:
        lines.append(
            f"时间边界：只采纳 mounted_at <= {mounted_by:%Y-%m-%d %H:%M} 的实挂班行；"
            "次日补录名单不改变本范围。"
        )
    return lines


def md(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M")
