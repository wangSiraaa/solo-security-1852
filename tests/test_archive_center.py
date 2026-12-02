"""档案中心岗位停用处置模块的验收测试。

主验收：``run_all()`` 的全部情景检查必须通过（覆盖题面每一条硬性要求）。
另加若干直达规则的单元测试，防止情景编排变动后核心判定失防。

运行：``python3 -m unittest discover -s tests -v``
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archive_center.audit import AuditLog
from archive_center.authority import assess
from archive_center.fixtures import (
    CONTACTS_CSV,
    D1_DUTY,
    D0_DUTY_BASE,
    D0_DUTY_YI_E_LATE,
    LOCKERS_CSV,
    build_async_desk,
    build_handover_desk,
    build_partial_early_desk,
    load_roster_via_legacy_tape,
)
from archive_center.impact import analyze_withdrawal
from archive_center.model import RosterEntry, at
from archive_center.scenarios import run_all
from archive_center.tape_source import (
    load_mounted_roster,
    roster_entries_from_duty_csv,
    issue_archive_tape,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_EXAMPLES = REPO_ROOT / "examples" / "archive"


class ScenarioAcceptanceTests(unittest.TestCase):
    def test_all_described_scenarios_pass(self) -> None:
        suite = run_all()
        failures = [
            f"[{case.key}] {c.name}: {c.detail}"
            for case in suite.cases
            for c in case.checks
            if not c.passed
        ]
        self.assertTrue(suite.all_passed, "情景验收失败:\n" + "\n".join(failures))
        self.assertGreaterEqual(sum(len(c.checks) for c in suite.cases), 90)


class OpeningAnswerTests(unittest.TestCase):
    def test_missing_temp_officer_stops_east_cabinet(self) -> None:
        desk = build_async_desk()
        scope = analyze_withdrawal(
            desk.world, event_id="T", person="DING", seat="GATE_SEAT",
            at=at("2026-12-01 08:30"), trigger="缺员")
        self.assertEqual(scope.answer_cabinet, "E")
        self.assertIn("东柜", scope.answer_text)
        fids = sorted(x["fid"] for x in scope.affected)
        self.assertEqual(fids, ["E_JIANZHEN", "N_GAOFANG"])
        w = next(v for v in scope.cabinet_verdicts if v.cid == "W")
        self.assertEqual(w.stop_functions, [])
        s = next(v for v in scope.cabinet_verdicts if v.cid == "S")
        self.assertEqual(s.stop_functions, [])

    def test_single_post_withdrawal_is_scoped_to_one_cabinet(self) -> None:
        desk = build_async_desk()
        scope = analyze_withdrawal(
            desk.world, event_id="T2", person="XIN", seat="S_SEAT",
            at=at("2026-12-01 08:30"), trigger="南柜辛缺员")
        self.assertEqual(scope.answer_cabinet, "S")
        self.assertEqual([x["fid"] for x in scope.affected], ["S_BORROW"])


class RosterTimeWindowTests(unittest.TestCase):
    def test_qualified_but_out_of_window_blocks_east(self) -> None:
        desk = build_handover_desk(roster_variant="yi_e_late")
        blocked = desk.deliver("T-E-01", at("2026-11-30 10:18"), "孙鉴")
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertIn("ROSTER_OUT_OF_WINDOW", blocked["assessment"].codes())
        # 同一世界 14:05 班段覆盖后可办。
        ok = assess(desk.world, "E", "E_JIANZHEN", at("2026-11-30 14:05"),
                    desk.world.commissions["T-E-01"])
        self.assertTrue(ok.ok, ok.summary())
        # 西柜交接不受影响。
        w = desk.deliver("T-W-01", at("2026-11-30 10:12"), "钱进")
        self.assertEqual(w["status"], "DELIVERED")

    def test_roster_csv_extension_columns_parse(self) -> None:
        entries = roster_entries_from_duty_csv(D0_DUTY_YI_E_LATE)
        yi_e = [e for e in entries if e.person == "YI" and e.seat == "E_SEAT"]
        self.assertEqual(len(yi_e), 1)
        self.assertEqual(yi_e[0].start, at("2026-11-30 14:00"))
        self.assertEqual(yi_e[0].mounted_at, at("2026-11-30 07:30"))


class PhysicalLocationTests(unittest.TestCase):
    def test_rerouted_item_marked_not_collected_blocks_east(self) -> None:
        desk = build_handover_desk(reroute_e_item=True)
        item = desk.world.items["VOL-E-01"]
        self.assertEqual(item.location, "W_DESK")
        self.assertTrue(item.marked_not_collected)
        out = desk.deliver("T-E-01", at("2026-11-30 10:18"), "孙鉴")
        self.assertEqual(out["status"], "BLOCKED")
        self.assertIn("ITEM_WRONG_LOCATION", out["assessment"].codes())
        self.assertFalse(desk.world.deliveries_for("T-E-01"))


class NoRedeliveryTests(unittest.TestCase):
    def test_released_file_is_not_redelivered_after_recovery(self) -> None:
        desk = build_handover_desk()
        first = desk.deliver("T-E-01", at("2026-11-30 10:18"), "孙鉴")
        self.assertEqual(first["status"], "DELIVERED")
        again = desk.deliver("T-E-01", at("2026-11-30 16:00"), "孙鉴")
        self.assertEqual(again["status"], "ALREADY_DELIVERED")
        self.assertEqual(len(desk.world.deliveries_for("T-E-01")), 1)


class LegacyTapeIntegrationTests(unittest.TestCase):
    def test_archive_tables_issue_seal_mount_and_query(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "terminal"
            issue_archive_tape(
                root, batch="B-TEST-ARCHIVE",
                contacts_body=CONTACTS_CSV, lockers_body=LOCKERS_CSV,
                duty_body=D1_DUTY, issued_at="2026-12-01T07:20:00+08:00")
            entries, joined, meta = load_mounted_roster(root)
            self.assertEqual(len(entries), 7)
            self.assertEqual(meta["batch"], "B-TEST-ARCHIVE")
            yi_e = [r for r in joined if r["person_id"] == "YI" and r["locker_id"] == "E"]
            self.assertTrue(yi_e and yi_e[0]["locker_number"] == "东柜 E-01")
            ding = [e for e in entries if e.person == "DING" and e.seat == "GATE_SEAT"]
            self.assertEqual(ding[0].start, at("2026-12-01 08:00"))

    def test_shipped_example_tables_match_fixtures(self) -> None:
        duty = (ARCHIVE_EXAMPLES / "duty-2026-12-01.csv").read_text(encoding="utf-8")
        self.assertEqual(duty.strip(), D1_DUTY.strip())
        late = (ARCHIVE_EXAMPLES / "duty-2026-11-30-yi-e-late.csv").read_text(encoding="utf-8")
        self.assertEqual(late.strip(), D0_DUTY_YI_E_LATE.strip())
        base = (ARCHIVE_EXAMPLES / "duty-2026-11-30-handover.csv").read_text(encoding="utf-8")
        self.assertEqual(base.strip(), D0_DUTY_BASE.strip())

    def test_helper_reads_back_via_legacy_path(self) -> None:
        entries, joined, meta, _root = load_roster_via_legacy_tape(
            D0_DUTY_BASE, batch="B-TEST-HELPER")
        self.assertEqual(len(entries), 7)
        self.assertTrue(any(r["locker_number"] == "西柜 W-01" for r in joined))
        self.assertTrue(meta["artifact_id"].startswith("duty-g1-"))


class AuditChainTests(unittest.TestCase):
    def test_hash_chain_detects_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            log = AuditLog(path)
            log.append("a", x=1)
            log.append("b", x=2)
            self.assertTrue(log.verify()["valid"])
            lines = path.read_text(encoding="utf-8").splitlines()
            import json
            evt = json.loads(lines[0])
            evt["x"] = 999
            lines[0] = json.dumps(evt, ensure_ascii=False, sort_keys=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tampered = AuditLog(path)
            self.assertFalse(tampered.verify()["valid"])


class AlternativeProviderTests(unittest.TestCase):
    def test_second_qualified_holder_means_business_stays_open(self) -> None:
        """丁缺员但丙是同组第二持权人且班卷/在场齐备 → 仍可用依赖，不停柜。"""
        desk = build_async_desk()
        w = desk.world
        w.roster.append(RosterEntry(
            person="BING", seat="GATE_SEAT", role="TEMP_PERM", qual="Q_GATE_SEAL",
            start=at("2026-12-01 08:00"), end=at("2026-12-01 16:00"),
            mounted_at=at("2026-12-01 07:20"), cabinet="GATE"))
        desk.sign_grant(group="PG_GATE", perm="P_GATE_SEAL", holder="BING",
                        seat="GATE_SEAT", valid_from=at("2026-12-01 08:00"),
                        valid_to=at("2026-12-01 16:00"), signed_at=at("2026-12-01 06:50"),
                        visual_zones=("E", "N"))
        desk.record_presence("BING", "GATE_SEAT", at("2026-12-01 08:00"),
                              at("2026-12-01 16:00"))
        scope = analyze_withdrawal(
            w, event_id="ALT", person="DING", seat="GATE_SEAT",
            at=at("2026-12-01 08:30"), trigger="丁缺员、丙可替")
        self.assertEqual(scope.affected, [])
        self.assertIsNone(scope.answer_cabinet)
        self.assertTrue(scope.alternatives)


class RecoverySlipGateTests(unittest.TestCase):
    def test_slip_waits_for_face_to_face_signback(self) -> None:
        desk = build_partial_early_desk()
        # 钥匙已换、新钥已亲认，但新在岗者尚未当面签回。
        desk.transfer_key("KEY_W", "JI", at("2026-12-02 07:33"))
        desk.confirm_key("KEY_W", "JI", at("2026-12-02 07:38"))
        slip = desk.evaluate_slip("W", at("2026-12-02 07:38"), new_holder="JI")
        self.assertEqual(slip.status, "WAITING")
        self.assertTrue(any("当面签回" in n for n in slip.notes), slip.notes)
        desk.sign_back("JI", "W_SEAT", "西柜早班接岗", at("2026-12-02 07:32"))
        slip2 = desk.evaluate_slip("W", at("2026-12-02 07:39"), new_holder="JI")
        self.assertEqual(slip2.status, "READY", slip2.notes)


if __name__ == "__main__":
    unittest.main()
