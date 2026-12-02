"""柜功能此刻是否可办的判定引擎。

判定只认三类在管事实（题目要求程序从这三者识别）：

1. 实挂班卷 ``world.roster``：时刻 t 落在班段内、班角色/资格/席位匹配、
   且该行在 t 之前已实际挂载（``mounted_at``，次日补录不回溯）；
2. 在手钥匙 ``world.keys``：钥匙此刻在当班掌席人手中，且新持钥人已亲自确认；
3. 签过的权限组 ``world.grants``：保全方签定、在有效期内，持权人本人在绑定
   席位、有在场目视确认，且该席位目视范围覆盖被办柜别。

另有两条业务硬规则：东柜发鉴真卷的独立核人不得与发卷掌席同一人；
交卷必须有对应实物此刻在本柜件位（接件台件位记录）。

预约开放说明只是客户侧的约定文字，不参与授权；停用职责未经新在岗者
当面签回，恢复联不会就绪（见 :mod:`archive_center.desk`）。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set

from .model import Assessment, CheckResult, PermDep, RoleDep
from .world import FUNCTIONS, ArchiveWorld


def _ok(code: str, detail: str, dep_kind: str = "", person: Optional[str] = None,
        cabinet: Optional[str] = None) -> CheckResult:
    return CheckResult(code=code, ok=True, detail=detail, dep_kind=dep_kind,
                       person=person, cabinet=cabinet)


def _block(code: str, detail: str, dep_kind: str = "", person: Optional[str] = None,
           cabinet: Optional[str] = None) -> CheckResult:
    return CheckResult(code=code, ok=False, detail=detail, dep_kind=dep_kind,
                       person=person, cabinet=cabinet)


def assess(
    world: ArchiveWorld,
    cid: str,
    fid: str,
    t: datetime,
    commission: Optional[Any] = None,
    *,
    exclude_persons: Optional[Set[str]] = None,
    mounted_by: Optional[datetime] = None,
) -> Assessment:
    """Evaluate one cabinet function at time ``t``.

    ``exclude_persons`` simulates a withdrawal/absence by removing those
    persons from every provider pool.  ``mounted_by`` restricts the roster to
    rows actually posted by that instant (used for yesterday-scope queries).
    """
    exclude = exclude_persons or set()
    spec = FUNCTIONS[fid]
    result = Assessment(cid=cid, fid=fid, at=t, ok=True)

    def add(cr: CheckResult) -> None:
        result.checks.append(cr)
        if not cr.ok:
            result.blockers.append(cr)
            result.ok = False

    # ------------------------------------------------------------ 申请要件
    if commission is not None:
        if not commission.legal:
            add(_block("APP_NOT_LEGAL", f"委托 {commission.ref} 申请不合法", "APP",
                       cabinet=cid))
        if not commission.approvals_complete:
            add(_block("APP_DOCS_INCOMPLETE",
                       f"委托 {commission.ref} 认可文件未齐", "APP", cabinet=cid))

    # ------------------------------------------------------------ 逐项依赖
    role_actors: Dict[str, str] = {}
    for dep in spec.requires:
        if isinstance(dep, RoleDep):
            _check_role_dep(world, dep, t, add, role_actors, exclude, mounted_by)
        elif isinstance(dep, PermDep):
            _check_perm_dep(world, dep, t, cid, add, result, exclude, mounted_by)

    # ------------------------------------------------------------ 独立性
    for dep in spec.requires:
        if isinstance(dep, RoleDep) and dep.independent_of:
            actor = role_actors.get(dep.role)
            other = role_actors.get(dep.independent_of)
            if actor is not None and other is not None and actor == other:
                add(_block(
                    "VERIFIER_NOT_INDEPENDENT",
                    f"{dep.label}：{world.person_name(actor)} 同时担任"
                    f"{dep.role} 与 {dep.independent_of}，独立核人不能与发卷掌席同人",
                    "VERIFY", person=actor, cabinet=cid,
                ))
            elif actor is not None and other is not None:
                add(_ok(
                    "VERIFIER_INDEPENDENT",
                    f"独立核人 {world.person_name(actor)} 与发卷掌席 "
                    f"{world.person_name(other)} 为不同人",
                    "VERIFY", person=actor, cabinet=cid,
                ))

    # ------------------------------------------------------------ 实物件位
    if commission is not None and spec.needs_item:
        _check_items(world, commission, cid, add)

    result.actors.update(role_actors)
    return result


def _check_role_dep(
    world: ArchiveWorld,
    dep: RoleDep,
    t: datetime,
    add,
    role_actors: Dict[str, str],
    exclude: Set[str],
    mounted_by: Optional[datetime],
) -> None:
    matching = [
        e for e in world.roster
        if e.active and e.role == dep.role and e.qual == dep.qual and e.seat == dep.seat
        and e.person not in exclude
    ]
    covering = [e for e in matching if e.covers(t, mounted_by=mounted_by)]

    if not covering:
        # 区分“资格/班段”与“根本没有班行”，这正是变异用例的考点。
        time_rows = [e for e in matching if e.mounted_at <= (mounted_by or t)]
        if time_rows:
            windows = "；".join(
                f"{world.person_name(e.person)} 班段 {e.start:%H:%M}-{e.end:%H:%M}"
                for e in sorted(time_rows, key=lambda e: e.start)
            )
            add(_block(
                "ROSTER_OUT_OF_WINDOW",
                f"{dep.label}：时刻 {t:%H:%M} 不在实挂班段内（{windows}）；"
                f"人可能具备 {dep.qual} 资格，但此刻该柜时段无人在岗",
                "ROSTER", cabinet=_seat_cabinet(dep.seat),
            ))
        elif matching:
            add(_block(
                "ROSTER_NOT_MOUNTED_YET",
                f"{dep.label}：相关班行挂载时间晚于 {t:%H:%M}，当时实挂班册中尚无此行",
                "ROSTER", cabinet=_seat_cabinet(dep.seat),
            ))
        else:
            add(_block(
                "ROSTER_NO_ON_DUTY",
                f"{dep.label}：实挂班册中没有 {dep.role}/{dep.qual}@{dep.seat} 的在岗班行",
                "ROSTER", cabinet=_seat_cabinet(dep.seat),
            ))
        return

    entry = sorted(covering, key=lambda e: (e.person, e.start))[0]
    actor = entry.person
    role_actors[dep.role] = actor
    add(_ok(
        "ROSTER_ON_DUTY",
        f"{dep.label}：{world.person_name(actor)} 在班段 {entry.start:%H:%M}-"
        f"{entry.end:%H:%M} 内实挂在岗（{dep.qual}）",
        "ROSTER", person=actor, cabinet=_seat_cabinet(dep.seat),
    ))

    pres = world.presence_at(actor, dep.seat, t)
    if pres is None or not pres.visual_confirmed:
        add(_block(
            "PRESENCE_NOT_CONFIRMED",
            f"{world.person_name(actor)} 的班行在，但 {dep.seat} 无在场目视确认记录",
            "ROSTER", person=actor, cabinet=_seat_cabinet(dep.seat),
        ))
    else:
        add(_ok("PRESENCE_CONFIRMED",
                f"{world.person_name(actor)} 此刻在 {dep.seat} 在场并经目视确认",
                "ROSTER", person=actor, cabinet=_seat_cabinet(dep.seat)))

    if dep.key_id is not None:
        key = world.keys.get(dep.key_id)
        if key is None:
            add(_block("KEY_RECORD_MISSING", f"在手钥匙记录中没有 {dep.key_id}",
                       "KEY", person=actor))
            return
        if key.holder != actor:
            add(_block(
                "KEY_NOT_IN_ACTOR_HAND",
                f"{key.label}（{dep.key_id}）在手持有人是 "
                f"{world.person_name(key.holder)}，与当班掌席 "
                f"{world.person_name(actor)} 不一致",
                "KEY", person=actor, cabinet=_seat_cabinet(dep.seat),
            ))
        elif not key.confirmed_for(actor, t):
            when = key.confirmed_at.strftime("%H:%M") if key.confirmed_at else "未确认"
            add(_block(
                "KEY_NOT_PERSONALLY_CONFIRMED",
                f"{key.label}（{dep.key_id}）虽在 {world.person_name(actor)} 手中，"
                f"但新钥亲自确认时间为 {when}，尚未完成新钥确认",
                "KEY", person=actor, cabinet=_seat_cabinet(dep.seat),
            ))
        else:
            add(_ok(
                "KEY_IN_HAND_CONFIRMED",
                f"{key.label}（{dep.key_id}）在 {world.person_name(actor)} 手中，"
                f"已于 {key.confirmed_at:%H:%M} 亲自完成新钥确认",
                "KEY", person=actor, cabinet=_seat_cabinet(dep.seat),
            ))


def _check_perm_dep(
    world: ArchiveWorld,
    dep: PermDep,
    t: datetime,
    cid: str,
    add,
    result: Assessment,
    exclude: Set[str],
    mounted_by: Optional[datetime] = None,
) -> None:
    grants = [
        g for g in world.grants_for(dep.group, dep.perm, t)
        if g.holder not in exclude
        and (mounted_by is None or g.signed_at <= mounted_by)
    ]
    if not grants:
        add(_block(
            "PERM_NOT_SIGNED_OR_EXPIRED",
            f"{dep.label}：保全方签过的权限组 {dep.group}/{dep.perm} 在 {t:%H:%M} "
            f"没有有效授权（未签定、已过有效段，或签定时间晚于该时刻的已知班册边界）",
            "PERM", cabinet=cid,
        ))
        return

    providers: List[CheckResult] = []
    working: Optional[Any] = None
    for g in grants:
        roster_here = [
            e for e in world.roster_at(t, seat=dep.seat, mounted_by=mounted_by)
            if e.person == g.holder and e.active
        ]
        pres = world.presence_at(g.holder, dep.seat, t)
        zone_ok = (not g.visual_zones) or (cid in g.visual_zones)
        if not roster_here:
            providers.append(_block(
                "PERM_HOLDER_NOT_ON_ROSTER",
                f"授权持权人 {world.person_name(g.holder)} 此刻不在 {dep.seat} 实挂班册上",
                "PERM", person=g.holder, cabinet=cid))
            continue
        if pres is None:
            providers.append(_block(
                "PERM_HOLDER_ABSENT",
                f"持权人 {world.person_name(g.holder)} 应在 {dep.seat} 掌席，"
                f"但此刻无在场记录；权限只能在该掌席目视范围使用",
                "PERM", person=g.holder, cabinet=cid))
            continue
        if not pres.visual_confirmed:
            providers.append(_block(
                "PERM_VISUAL_NOT_CONFIRMED",
                f"持权人 {world.person_name(g.holder)} 在 {dep.seat}，但目视确认缺失",
                "PERM", person=g.holder, cabinet=cid))
            continue
        if not zone_ok:
            providers.append(_block(
                "PERM_VISUAL_ZONE_EXCLUDED",
                f"{dep.group} 授权席位 {dep.seat} 的目视范围 {list(g.visual_zones)} "
                f"不覆盖 {cid} 柜",
                "PERM", person=g.holder, cabinet=cid))
            continue
        working = g
        break

    if working is not None:
        add(_ok(
            "PERM_USABLE_IN_VISUAL_RANGE",
            f"{dep.label}：{world.person_name(working.holder)} 持有效授权，"
            f"在 {dep.seat} 在场目视范围内可为 {cid} 柜使用",
            "PERM", person=working.holder, cabinet=cid,
        ))
        result.actors[f"perm:{dep.perm}"] = working.holder
    else:
        # 保留每一个候选持权人的具体缺口，供“仍可用依赖”解释与逐柜核去向。
        for p in providers:
            add(p)
        if not providers:
            add(_block("PERM_NO_USABLE_HOLDER",
                      f"{dep.label}：权限组有授权但无可用持权人", "PERM", cabinet=cid))


def _check_items(world: ArchiveWorld, commission: Any, cid: str, add) -> None:
    for item_id in commission.item_ids:
        item = world.items.get(item_id)
        if item is None:
            add(_block("ITEM_RECORD_MISSING",
                       f"接件台件位记录中找不到实物 {item_id}", "ITEM", cabinet=cid))
            continue
        if item.location != cid:
            mark = ""
            if item.marked_not_collected:
                mark = "；收件席已标明“尚未领走”"
            add(_block(
                "ITEM_WRONG_LOCATION",
                f"委托 {commission.ref} 所需实物 {item.item_id}（{item.title}）"
                f"此刻件位在 {item.location_label or item.location}，不在 {cid} 柜{mark}",
                "ITEM", cabinet=cid,
            ))
        elif item.collected:
            add(_ok(
                "ITEM_ALREADY_COLLECTED",
                f"实物 {item.item_id} 已于 {item.collected_at:%H:%M} 由 "
                f"{item.collected_by} 领走",
                "ITEM", cabinet=cid,
            ))
        else:
            add(_ok(
                "ITEM_AT_CABINET",
                f"实物 {item.item_id}（{item.title}）在 {cid} 柜件位、未领走",
                "ITEM", cabinet=cid,
            ))


def _seat_cabinet(seat: str) -> Optional[str]:
    from .world import SEAT_CABINET

    return SEAT_CABINET.get(seat)


def function_ready_at(world: ArchiveWorld, fid: str, t: datetime,
                      commission: Optional[Any] = None,
                      **kwargs: Any) -> Assessment:
    return assess(world, FUNCTIONS[fid].cid, fid, t, commission, **kwargs)
