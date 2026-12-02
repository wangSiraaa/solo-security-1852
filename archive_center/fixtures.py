"""情景夹具：题目点名的人、柜、班卷、钥匙、权限组与委托。

所有时间都是档案中心挂钟时间（naive datetime）。班卷同时以
“扩展列 CSV 文本”形式存在，既可直接喂给本引擎的 CSV 解析器，也可通过
旧接带系统 ``duty_tape`` 验签挂载后再由 :mod:`archive_center.tape_source`
读回——主批处理与“班卷变异”用后者走一遍真实链路。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from .desk import ArchiveDesk
from .model import at
from .tape_source import issue_archive_tape, load_mounted_roster, roster_entries_from_duty_csv

# ---------------------------------------------------------------- 时间锚点
D0 = "2026-11-30"          # 昨天：甲乙接两项的挂载件
D1 = "2026-12-01"          # 今天：少临时权限员 + 西柜换人 + 东柜共享依赖晚恢复
D2 = "2026-12-02"          # 次日：新柜单·部分席早到

T_D0_HANDOVER = at(f"{D0} 10:00")
T_D0_PROCESS_W = at(f"{D0} 10:12")
T_D0_PROCESS_E = at(f"{D0} 10:18")
T_D0_WITHDRAW = at(f"{D0} 15:00")
T_D1_ROLLCALL = at(f"{D1} 08:30")
T_D1_INTAKE = at(f"{D1} 08:45")
T_D1_W_HANDOVER_DONE = at(f"{D1} 09:12")
T_D1_W_OPEN = at(f"{D1} 09:15")
T_D1_W_DELIVER_1 = at(f"{D1} 09:20")
T_D1_W_DELIVER_2 = at(f"{D1} 09:25")
T_D1_W_DELIVER_5 = at(f"{D1} 09:27")
T_D1_E_BLOCKED = at(f"{D1} 09:30")
T_D1_E_REFUSE = at(f"{D1} 09:35")
T_D1_GATE_RECOVER = at(f"{D1} 14:20")
T_D1_E_OPEN = at(f"{D1} 14:25")
T_D1_E_RESUME = at(f"{D1} 14:28")
T_D1_E_DELIVER_3 = at(f"{D1} 14:35")
T_D1_E_DELIVER_4 = at(f"{D1} 14:40")
T_D1_E_DELIVER_5 = at(f"{D1} 14:45")
T_D1_REPROCESS = at(f"{D1} 15:00")

# ---------------------------------------------------------------- 旧磁带 CSV
CONTACTS_CSV = """person_id,name,abbr
JIA,甲,甲
YI,乙,乙
DING,丁,丁
BING,丙,丙
WU,戊,戊
JI,己,己
REN,壬,壬
GENG,庚,庚
XIN,辛,辛
LIN,林理,林
QIN,秦保全,秦
"""

LOCKERS_CSV = """locker_id,locker_number
W,西柜 W-01
E,东柜 E-01
N,北柜 N-01
S,南柜 S-01
GATE,保全目视席 G-00
"""

# 昨天（D0）原始实挂班卷：甲西柜保管员（08-10 交出）兼东柜独立核人（全天）；
# 乙 10:00 起接西柜、09:00 起在东柜发卷时段；丁在 GATE_SEAT 持共用鉴封权限。
D0_DUTY_BASE = """date,shift,person_id,locker_id,cabinet,role,qual,seat,start,end,mounted_at
2026-11-30,day,JIA,W,W,CUSTODIAN,Q_W_CUSTODY,W_SEAT,08:00,10:00,2026-11-30 07:30
2026-11-30,day,YI,W,W,CUSTODIAN,Q_W_CUSTODY,W_SEAT,10:00,18:00,2026-11-30 07:30
2026-11-30,day,YI,E,E,OPERATOR,Q_E_OP,E_SEAT,09:00,17:00,2026-11-30 07:30
2026-11-30,day,JIA,E,E,VERIFIER,Q_E_VERIFY,E_VERIFY_SEAT,08:00,18:00,2026-11-30 07:30
2026-11-30,day,DING,GATE,GATE,TEMP_PERM,Q_GATE_SEAL,GATE_SEAT,08:00,16:00,2026-11-30 07:30
2026-11-30,day,GENG,N,N,CUSTODIAN,Q_N_CUSTODY,N_SEAT,08:00,18:00,2026-11-30 07:30
2026-11-30,day,XIN,S,S,CUSTODIAN,Q_S_CUSTODY,S_SEAT,08:00,18:00,2026-11-30 07:30
"""

# 变异一：只改实际班卷——乙仍有 Q_E_OP 资格，但东柜班段改成 14:00 才开始。
D0_DUTY_YI_E_LATE = D0_DUTY_BASE.replace(
    "2026-11-30,day,YI,E,E,OPERATOR,Q_E_OP,E_SEAT,09:00,17:00,2026-11-30 07:30",
    "2026-11-30,day,YI,E,E,OPERATOR,Q_E_OP,E_SEAT,14:00,17:00,2026-11-30 07:30",
)

# 今天（D1）主批处理班卷：西柜 09:00 由甲换乙；东柜乙全天发卷、甲全天核人；
# 丁的临时权限班段在列但本人缺员（无在场记录）。
D1_DUTY = """date,shift,person_id,locker_id,cabinet,role,qual,seat,start,end,mounted_at
2026-12-01,day,JIA,W,W,CUSTODIAN,Q_W_CUSTODY,W_SEAT,08:00,09:00,2026-12-01 07:20
2026-12-01,day,YI,W,W,CUSTODIAN,Q_W_CUSTODY,W_SEAT,09:00,18:00,2026-12-01 07:20
2026-12-01,day,YI,E,E,OPERATOR,Q_E_OP,E_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,JIA,E,E,VERIFIER,Q_E_VERIFY,E_VERIFY_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,DING,GATE,GATE,TEMP_PERM,Q_GATE_SEAL,GATE_SEAT,08:00,16:00,2026-12-01 07:20
2026-12-01,day,GENG,N,N,CUSTODIAN,Q_N_CUSTODY,N_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,XIN,S,S,CUSTODIAN,Q_S_CUSTODY,S_SEAT,08:00,18:00,2026-12-01 07:20
"""

# 次日（D2）新柜单：西柜早班 07:30 起由己接；东柜班段仍 08:00 起由壬接。
D2_DUTY = """date,shift,person_id,locker_id,cabinet,role,qual,seat,start,end,mounted_at
2026-12-02,early,JI,W,W,CUSTODIAN,Q_W_CUSTODY,W_SEAT,07:30,15:30,2026-12-02 06:50
2026-12-02,day,REN,E,E,OPERATOR,Q_E_OP,E_SEAT,08:00,16:00,2026-12-02 06:50
2026-12-02,day,JIA,E,E,VERIFIER,Q_E_VERIFY,E_VERIFY_SEAT,08:00,16:00,2026-12-02 06:50
2026-12-02,day,BING,GATE,GATE,TEMP_PERM,Q_GATE_SEAL,GATE_SEAT,08:00,16:00,2026-12-02 06:50
2026-12-02,day,GENG,N,N,CUSTODIAN,Q_N_CUSTODY,N_SEAT,08:00,18:00,2026-12-02 06:50
2026-12-02,day,XIN,S,S,CUSTODIAN,Q_S_CUSTODY,S_SEAT,08:00,18:00,2026-12-02 06:50
"""

# 同一依赖换人两次演练用班卷（D1 下午，丁先在席）。
D1_T2_DUTY = """date,shift,person_id,locker_id,cabinet,role,qual,seat,start,end,mounted_at
2026-12-01,afternoon,DING,GATE,GATE,TEMP_PERM,Q_GATE_SEAL,GATE_SEAT,14:00,18:00,2026-12-01 13:50
2026-12-01,day,YI,E,E,OPERATOR,Q_E_OP,E_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,JIA,E,E,VERIFIER,Q_E_VERIFY,E_VERIFY_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,GENG,N,N,CUSTODIAN,Q_N_CUSTODY,N_SEAT,08:00,18:00,2026-12-01 07:20
2026-12-01,day,XIN,S,S,CUSTODIAN,Q_S_CUSTODY,S_SEAT,08:00,18:00,2026-12-01 07:20
"""

ALL_PEOPLE = [
    ("JIA", "甲", "资深保管员 / 东柜独立核人", ["Q_W_CUSTODY", "Q_E_VERIFY"]),
    ("YI", "乙", "合格接替人（西柜保管、东柜发卷）", ["Q_W_CUSTODY", "Q_E_OP"]),
    ("DING", "丁", "临时权限员（PG_GATE 共用鉴封）", ["Q_GATE_SEAL"]),
    ("BING", "丙", "临时权限员（接替丁）", ["Q_GATE_SEAL"]),
    ("WU", "戊", "临时权限员（第二次接替）", ["Q_GATE_SEAL"]),
    ("JI", "己", "西柜新早班保管员", ["Q_W_CUSTODY"]),
    ("REN", "壬", "东柜新发卷掌席", ["Q_E_OP"]),
    ("GENG", "庚", "北柜保管员", ["Q_N_CUSTODY"]),
    ("XIN", "辛", "南柜保管员", ["Q_S_CUSTODY"]),
    ("LIN", "林理", "接件台经营员", []),
    ("QIN", "秦保全", "保全方权限组签定人", []),
]


def add_people(desk: ArchiveDesk) -> None:
    for pid, name, title, quals in ALL_PEOPLE:
        desk.add_person(pid, name, title, quals)


def desk_from_duty_csv(duty_csv: str, *, audit_path: Optional[str] = None) -> ArchiveDesk:
    desk = ArchiveDesk(audit_path=audit_path)
    add_people(desk)
    desk.mount_roster(roster_entries_from_duty_csv(duty_csv), note="实挂班卷（扩展 duty 表）")
    return desk


def load_roster_via_legacy_tape(
    duty_csv: str,
    *,
    batch: str,
    tmpdir: Optional[str] = None,
    issued_at: str = "2026-12-01T07:20:00+08:00",
):
    """Issue the CSV trio through the old sealed tape terminal and read roster back."""
    own_tmp = None
    if tmpdir is None:
        own_tmp = tempfile.TemporaryDirectory()
        tmpdir = own_tmp.name
    root = Path(tmpdir) / "duty-terminal"
    issue_archive_tape(
        root, batch=batch, contacts_body=CONTACTS_CSV, lockers_body=LOCKERS_CSV,
        duty_body=duty_csv, issued_at=issued_at,
    )
    entries, joined, meta = load_mounted_roster(root)
    if own_tmp is not None:
        # 调用方已拿到需要的值；目录随进程临时目录清理即可，这里不立即 close
        # 以便测试中可继续用 QueryEndpoint（本函数返回后不再依赖）。
        own_tmp.cleanup()
    return entries, joined, meta, root


# ---------------------------------------------------------------- 昨天挂载件
def build_handover_desk(*, roster_variant: str = "base",
                       reroute_e_item: bool = False,
                       audit_path: Optional[str] = None) -> ArchiveDesk:
    """题目第一段“当时挂载件”的世界（D0 10:18 时点状态）。

    roster_variant: ``base`` 照原班卷；``yi_e_late`` 只把乙的东柜班段改到 14:00。
    reroute_e_item: 只把东柜所需实物送往西柜收件席并标“尚未领走”。
    """
    duty_csv = D0_DUTY_YI_E_LATE if roster_variant == "yi_e_late" else D0_DUTY_BASE
    desk = desk_from_duty_csv(duty_csv, audit_path=audit_path)
    wd = at(f"{D0} 07:40")

    # 保全方签定的各柜功能权限组（交接后乙持西/东操作权，甲保留东柜独立核验）。
    desk.sign_grant(group="PG_W", perm="P_W_ISSUE", holder="JIA", seat="W_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=T_D0_HANDOVER,
                     signed_at=wd, visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_CUSTODY", holder="JIA", seat="W_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=T_D0_HANDOVER,
                     signed_at=wd, visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_ISSUE", holder="YI", seat="W_SEAT",
                     valid_from=T_D0_HANDOVER, valid_to=at(f"{D0} 18:00"),
                     signed_at=at(f"{D0} 09:50"), visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_CUSTODY", holder="YI", seat="W_SEAT",
                     valid_from=T_D0_HANDOVER, valid_to=at(f"{D0} 18:00"),
                     signed_at=at(f"{D0} 09:50"), visual_zones=("W",))
    desk.sign_grant(group="PG_E", perm="P_E_OP", holder="YI", seat="E_SEAT",
                     valid_from=at(f"{D0} 09:00"), valid_to=at(f"{D0} 17:00"),
                     signed_at=wd, visual_zones=("E",))
    desk.sign_grant(group="PG_E", perm="P_E_VERIFY", holder="JIA", seat="E_VERIFY_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=at(f"{D0} 18:00"),
                     signed_at=wd, visual_zones=("E",))
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="DING", seat="GATE_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=at(f"{D0} 16:00"),
                     signed_at=wd, visual_zones=("E", "N"))
    desk.sign_grant(group="PG_N", perm="P_N_ISSUE", holder="GENG", seat="N_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=at(f"{D0} 18:00"),
                     signed_at=wd, visual_zones=("N",))
    desk.sign_grant(group="PG_S", perm="P_S_ISSUE", holder="XIN", seat="S_SEAT",
                     valid_from=at(f"{D0} 08:00"), valid_to=at(f"{D0} 18:00"),
                     signed_at=wd, visual_zones=("S",))

    # 在手钥匙：交接前西/东钥都在甲手（甲兼管），两处实际换钥给乙并亲认。
    desk.register_key("KEY_W", "W", "西柜钥匙", "JIA", confirmed_at=at(f"{D0} 08:05"))
    desk.register_key("KEY_E", "E", "东柜钥匙", "JIA", confirmed_at=at(f"{D0} 08:05"))
    desk.register_key("KEY_N", "N", "北柜钥匙", "GENG", confirmed_at=at(f"{D0} 08:05"))
    desk.register_key("KEY_S", "S", "南柜钥匙", "XIN", confirmed_at=at(f"{D0} 08:05"))

    # 在场目视
    desk.record_presence("JIA", "W_SEAT", at(f"{D0} 08:00"), at(f"{D0} 10:10"))
    desk.record_presence("YI", "W_SEAT", T_D0_HANDOVER, at(f"{D0} 18:00"))
    desk.record_presence("YI", "E_SEAT", at(f"{D0} 09:00"), at(f"{D0} 17:00"))
    desk.record_presence("JIA", "E_VERIFY_SEAT", at(f"{D0} 08:00"), at(f"{D0} 18:00"))
    desk.record_presence("DING", "GATE_SEAT", at(f"{D0} 08:00"), at(f"{D0} 16:00"))
    desk.record_presence("GENG", "N_SEAT", at(f"{D0} 08:00"), at(f"{D0} 18:00"))
    desk.record_presence("XIN", "S_SEAT", at(f"{D0} 08:00"), at(f"{D0} 18:00"))

    # 当时挂载件中的交接事实：甲签西柜接库；乙当场当面签回两项；两处换钥亲认。
    desk.audit.append("jieku_signed_by_custodian", person="JIA", cabinet="W",
                      at=T_D0_HANDOVER.isoformat(), document="西柜接库单")
    desk.sign_back("YI", "W_SEAT", "西柜保管员接岗", at(f"{D0} 10:01"))
    desk.sign_back("YI", "E_SEAT", "东柜发卷掌席接岗", at(f"{D0} 10:02"))
    desk.transfer_key("KEY_W", "YI", at(f"{D0} 10:02"))
    desk.confirm_key("KEY_W", "YI", at(f"{D0} 10:05"))
    desk.transfer_key("KEY_E", "YI", at(f"{D0} 10:03"))
    desk.confirm_key("KEY_E", "YI", at(f"{D0} 10:06"))

    # 接件台案卷与实物
    desk.add_item("VOL-W-01", "AJ-2026-1130-W", "西柜借出案卷（钱进）", "W",
                  "CABINET", "西柜件位")
    desk.add_item("VOL-E-01", "AJ-2026-1130-E", "东柜鉴真卷（孙鉴）", "E",
                  "CABINET", "东柜件位")
    desk.add_commission(
        ref="T-W-01", client="钱进", case_ref="AJ-2026-1130-W", cabinet="W",
        fid="W_BORROW", item_ids=["VOL-W-01"], applied_at=at(f"{D0} 10:08"),
        deadline=at(f"{D0} 17:00"),
        appointment_open_note="预约单：西柜 10:00 后可借", batch_ref="B-D0",
        note="甲签接库、乙接西柜后的首批申请")
    desk.add_commission(
        ref="T-E-01", client="孙鉴", case_ref="AJ-2026-1130-E", cabinet="E",
        fid="E_JIANZHEN", item_ids=["VOL-E-01"], applied_at=at(f"{D0} 10:08"),
        deadline=at(f"{D0} 17:00"),
        appointment_open_note="预约单：东柜全天可发鉴真卷", batch_ref="B-D0",
        note="甲兼东柜独立核人、乙接东柜发卷后的首批申请")

    if reroute_e_item:
        # 只动实物：东柜所需鉴真卷被送往另一柜（西柜收件席），收件席标尚未领走。
        desk.move_item("VOL-E-01", "W_DESK", "DESK", "西柜收件席（代收件位）",
                       at(f"{D0} 09:45"), mark_not_collected=True)
    return desk


# ---------------------------------------------------------------- 今天主批处理
def build_async_desk(*, duty_csv: str = D1_DUTY,
                     audit_path: Optional[str] = None) -> ArchiveDesk:
    """D1 08:30 班前状态：丁在班卷上但无在场记录（少一个临时权限员）。"""
    desk = desk_from_duty_csv(duty_csv, audit_path=audit_path)
    t_sign = at(f"{D1} 06:50")

    # 西柜：甲值早班 08-09，乙 09 起接（权限组按新柜单另签）。
    desk.sign_grant(group="PG_W", perm="P_W_ISSUE", holder="JIA", seat="W_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 09:00"),
                     signed_at=t_sign, visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_CUSTODY", holder="JIA", seat="W_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 09:00"),
                     signed_at=t_sign, visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_ISSUE", holder="YI", seat="W_SEAT",
                     valid_from=at(f"{D1} 09:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 08:50"), visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_CUSTODY", holder="YI", seat="W_SEAT",
                     valid_from=at(f"{D1} 09:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 08:50"), visual_zones=("W",))
    # 东柜：乙全天发卷，甲全天独立核人。
    desk.sign_grant(group="PG_E", perm="P_E_OP", holder="YI", seat="E_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=t_sign, visual_zones=("E",))
    desk.sign_grant(group="PG_E", perm="P_E_VERIFY", holder="JIA", seat="E_VERIFY_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=t_sign, visual_zones=("E",))
    # 共用依赖：丁是 PG_GATE 当天上午唯一签权持权人（人未到）。
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="DING", seat="GATE_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 16:00"),
                     signed_at=t_sign, visual_zones=("E", "N"))
    desk.sign_grant(group="PG_N", perm="P_N_ISSUE", holder="GENG", seat="N_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=t_sign, visual_zones=("N",))
    desk.sign_grant(group="PG_S", perm="P_S_ISSUE", holder="XIN", seat="S_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=t_sign, visual_zones=("S",))

    # 钥匙（西钥早上在甲手，09:10 才换乙；东钥在乙手已亲认）。
    desk.register_key("KEY_W", "W", "西柜钥匙", "JIA", confirmed_at=at(f"{D1} 07:55"))
    desk.register_key("KEY_E", "E", "东柜钥匙", "YI", confirmed_at=at(f"{D1} 07:55"))
    desk.register_key("KEY_N", "N", "北柜钥匙", "GENG", confirmed_at=at(f"{D1} 07:55"))
    desk.register_key("KEY_S", "S", "南柜钥匙", "XIN", confirmed_at=at(f"{D1} 07:55"))

    # 在场：唯独 GATE_SEAT 没有丁的在场记录。
    desk.record_presence("JIA", "W_SEAT", at(f"{D1} 08:00"), at(f"{D1} 09:00"))
    desk.record_presence("YI", "E_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("JIA", "E_VERIFY_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("GENG", "N_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("XIN", "S_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.audit.append("temp_permission_officer_absent", person="DING", seat="GATE_SEAT",
                     at=T_D1_ROLLCALL.isoformat(), note="早点名未到，无在场目视记录")
    return desk


def add_async_commissions(desk: ArchiveDesk) -> None:
    """08:45 接件台登记的一批委托（含同一案卷跨西/东两条线）。"""
    rows = [
        ("VOL-W-1201-01", "AJ-2026-1201-01", "西柜借档卷·赵河", "W", "CABINET", "西柜件位"),
        ("VOL-W-1201-02", "AJ-2026-1201-02", "西柜借档卷·钱岚", "W", "CABINET", "西柜件位"),
        ("VOL-E-1201-03", "AJ-2026-1201-03", "东柜鉴真卷·孙衡（期限12:00）", "E", "CABINET", "东柜件位"),
        ("VOL-E-1201-04", "AJ-2026-1201-04", "东柜鉴真卷·周明", "E", "CABINET", "东柜件位"),
        ("VOL-W-1201-05", "AJ-2026-1201-05", "吴岸案卷·西柜卷", "W", "CABINET", "西柜件位"),
        ("VOL-E-1201-05", "AJ-2026-1201-05", "吴岸案卷·东柜鉴真副本", "E", "CABINET", "东柜件位"),
    ]
    for iid, case, title, loc, kind, label in rows:
        desk.add_item(iid, case, title, loc, kind, label)

    desk.add_commission(ref="W-1201-01", client="赵河", case_ref="AJ-2026-1201-01",
                        cabinet="W", fid="W_BORROW", item_ids=["VOL-W-1201-01"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 11:00"),
                        appointment_open_note="预约开放说明：西柜 09:00-18:00",
                        batch_ref="B-1201")
    desk.add_commission(ref="W-1201-02", client="钱岚", case_ref="AJ-2026-1201-02",
                        cabinet="W", fid="W_BORROW", item_ids=["VOL-W-1201-02"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 17:00"),
                        appointment_open_note="预约开放说明：西柜 09:00-18:00",
                        batch_ref="B-1201")
    desk.add_commission(ref="E-1201-03", client="孙衡", case_ref="AJ-2026-1201-03",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E-1201-03"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 12:00"),
                        appointment_open_note="预约开放说明：东柜 09:00-17:00 可发鉴真卷",
                        batch_ref="B-1201")
    desk.add_commission(ref="E-1201-04", client="周明", case_ref="AJ-2026-1201-04",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E-1201-04"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 17:00"),
                        appointment_open_note="预约开放说明：东柜 09:00-17:00 可发鉴真卷",
                        batch_ref="B-1201")
    desk.add_commission(ref="W-1201-05", client="吴岸", case_ref="AJ-2026-1201-05",
                        cabinet="W", fid="W_BORROW", item_ids=["VOL-W-1201-05"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 17:00"),
                        appointment_open_note="预约开放说明：西柜 09:00-18:00",
                        batch_ref="B-1201")
    desk.add_commission(ref="E-1201-05", client="吴岸", case_ref="AJ-2026-1201-05",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E-1201-05"],
                        applied_at=T_D1_INTAKE, deadline=at(f"{D1} 17:00"),
                        appointment_open_note="预约开放说明：东柜 09:00-17:00 可发鉴真卷",
                        batch_ref="B-1201")


# ---------------------------------------------------------------- D2 早到
def build_partial_early_desk(*, audit_path: Optional[str] = None) -> ArchiveDesk:
    desk = desk_from_duty_csv(D2_DUTY, audit_path=audit_path)
    t_sign = at(f"{D2} 06:40")
    desk.sign_grant(group="PG_W", perm="P_W_ISSUE", holder="JI", seat="W_SEAT",
                     valid_from=at(f"{D2} 07:30"), valid_to=at(f"{D2} 15:30"),
                     signed_at=t_sign, visual_zones=("W",))
    desk.sign_grant(group="PG_W", perm="P_W_CUSTODY", holder="JI", seat="W_SEAT",
                     valid_from=at(f"{D2} 07:30"), valid_to=at(f"{D2} 15:30"),
                     signed_at=t_sign, visual_zones=("W",))
    desk.sign_grant(group="PG_E", perm="P_E_OP", holder="REN", seat="E_SEAT",
                     valid_from=at(f"{D2} 08:00"), valid_to=at(f"{D2} 16:00"),
                     signed_at=t_sign, visual_zones=("E",))
    desk.sign_grant(group="PG_E", perm="P_E_VERIFY", holder="JIA", seat="E_VERIFY_SEAT",
                     valid_from=at(f"{D2} 08:00"), valid_to=at(f"{D2} 16:00"),
                     signed_at=t_sign, visual_zones=("E",))
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="BING", seat="GATE_SEAT",
                     valid_from=at(f"{D2} 08:00"), valid_to=at(f"{D2} 16:00"),
                     signed_at=t_sign, visual_zones=("E", "N"))
    desk.sign_grant(group="PG_N", perm="P_N_ISSUE", holder="GENG", seat="N_SEAT",
                     valid_from=at(f"{D2} 08:00"), valid_to=at(f"{D2} 18:00"),
                     signed_at=t_sign, visual_zones=("N",))
    desk.sign_grant(group="PG_S", perm="P_S_ISSUE", holder="XIN", seat="S_SEAT",
                     valid_from=at(f"{D2} 08:00"), valid_to=at(f"{D2} 18:00"),
                     signed_at=t_sign, visual_zones=("S",))

    # 钥匙上一班在乙手；新柜单换人时实际换钥并由新人亲认（时间由情景脚本驱动）。
    desk.register_key("KEY_W", "W", "西柜钥匙", "YI", confirmed_at=at(f"{D1} 17:00"))
    desk.register_key("KEY_E", "E", "东柜钥匙", "YI", confirmed_at=at(f"{D1} 17:00"))
    desk.register_key("KEY_N", "N", "北柜钥匙", "GENG", confirmed_at=at(f"{D2} 07:00"))
    desk.register_key("KEY_S", "S", "南柜钥匙", "XIN", confirmed_at=at(f"{D2} 07:00"))

    # 西席己 07:30 已在；东席各角色班段 08:00 才开始（壬 07:45 才到，由脚本记录）。
    desk.record_presence("JI", "W_SEAT", at(f"{D2} 07:30"), at(f"{D2} 15:30"))
    desk.record_presence("JIA", "E_VERIFY_SEAT", at(f"{D2} 08:00"), at(f"{D2} 16:00"))
    desk.record_presence("BING", "GATE_SEAT", at(f"{D2} 08:00"), at(f"{D2} 16:00"))
    desk.record_presence("GENG", "N_SEAT", at(f"{D2} 08:00"), at(f"{D2} 18:00"))
    desk.record_presence("XIN", "S_SEAT", at(f"{D2} 08:00"), at(f"{D2} 18:00"))

    desk.add_item("VOL-W2-01", "AJ-2026-1202-W", "西柜早班卷·早到客户", "W",
                  "CABINET", "西柜件位")
    desk.add_commission(ref="W2-01", client="早到客户·白露", case_ref="AJ-2026-1202-W",
                        cabinet="W", fid="W_BORROW", item_ids=["VOL-W2-01"],
                        applied_at=at(f"{D2} 07:35"), deadline=at(f"{D2} 08:30"),
                        appointment_open_note="新柜单：西柜早班 07:30 开放",
                        batch_ref="GD-1202-01")
    desk.add_item("VOL-E2-01", "AJ-2026-1202-E", "东柜鉴真卷·预约早到", "E",
                  "CABINET", "东柜件位")
    desk.add_commission(ref="E2-01", client="预约客户·青松", case_ref="AJ-2026-1202-E",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E2-01"],
                        applied_at=at(f"{D2} 07:50"), deadline=at(f"{D2} 09:00"),
                        appointment_open_note="预约开放说明：东柜今日 07:45 提前开放（与实挂班段不符）",
                        batch_ref="GD-1202-01")
    return desk


# ---------------------------------------------------------------- 依赖换人两次
def build_twice_desk(*, audit_path: Optional[str] = None) -> ArchiveDesk:
    desk = desk_from_duty_csv(D1_T2_DUTY, audit_path=audit_path)
    t_sign = at(f"{D1} 13:40")
    desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="DING", seat="GATE_SEAT",
                     valid_from=at(f"{D1} 14:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=t_sign, visual_zones=("E", "N"))
    desk.sign_grant(group="PG_E", perm="P_E_OP", holder="YI", seat="E_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 07:20"), visual_zones=("E",))
    desk.sign_grant(group="PG_E", perm="P_E_VERIFY", holder="JIA", seat="E_VERIFY_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 07:20"), visual_zones=("E",))
    desk.sign_grant(group="PG_N", perm="P_N_ISSUE", holder="GENG", seat="N_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 07:20"), visual_zones=("N",))
    desk.sign_grant(group="PG_S", perm="P_S_ISSUE", holder="XIN", seat="S_SEAT",
                     valid_from=at(f"{D1} 08:00"), valid_to=at(f"{D1} 18:00"),
                     signed_at=at(f"{D1} 07:20"), visual_zones=("S",))

    desk.register_key("KEY_E", "E", "东柜钥匙", "YI", confirmed_at=at(f"{D1} 07:55"))
    desk.register_key("KEY_N", "N", "北柜钥匙", "GENG", confirmed_at=at(f"{D1} 07:55"))
    desk.register_key("KEY_S", "S", "南柜钥匙", "XIN", confirmed_at=at(f"{D1} 07:55"))
    # 共用鉴封实物（权限组的物理锚点），随临时权限员换人交接。
    desk.register_key("KEY_GATE", "GATE", "共用鉴封实物 SEAL-GATE", "DING",
                      confirmed_at=at(f"{D1} 14:05"))

    desk.record_presence("DING", "GATE_SEAT", at(f"{D1} 14:00"), at(f"{D1} 18:00"))
    desk.record_presence("YI", "E_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("JIA", "E_VERIFY_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("GENG", "N_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))
    desk.record_presence("XIN", "S_SEAT", at(f"{D1} 08:00"), at(f"{D1} 18:00"))

    desk.add_item("VOL-E-T2-1", "AJ-2026-1201-T2E1", "东柜鉴真卷·秦朗（首轮）", "E",
                  "CABINET", "东柜件位")
    desk.add_item("VOL-N-T2-1", "AJ-2026-1201-T2N1", "北柜高值核放件·沈渡（首轮）", "N",
                  "CABINET", "北柜件位")
    desk.add_commission(ref="E-T2-1", client="秦朗", case_ref="AJ-2026-1201-T2E1",
                        cabinet="E", fid="E_JIANZHEN", item_ids=["VOL-E-T2-1"],
                        applied_at=at(f"{D1} 14:55"), deadline=at(f"{D1} 18:00"),
                        batch_ref="DRILL-T2")
    desk.add_commission(ref="N-T2-1", client="沈渡", case_ref="AJ-2026-1201-T2N1",
                        cabinet="N", fid="N_GAOFANG", item_ids=["VOL-N-T2-1"],
                        applied_at=at(f"{D1} 14:55"), deadline=at(f"{D1} 18:00"),
                        batch_ref="DRILL-T2")
    return desk
