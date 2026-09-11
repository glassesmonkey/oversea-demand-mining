#!/usr/bin/env python3
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import so_coverage  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _write_pack(
    root: Path,
    *,
    resume_not_before="2026-09-05",
    next_host="livefontgenerator.com",
    stop_kind="quota_exhausted",
):
    (root / "ledger").mkdir(parents=True)
    (root / "artifacts" / "search_overview").mkdir(parents=True)
    (root / "GOAL.md").write_text(
        "---\nstatus: active\nupdated: 2026-09-04\nnext_action: wait\n---\n",
        encoding="utf-8",
    )
    rows = [
        {"host": "skip.example", "status": "exclude", "rule": "big_brand"},
        {
            "host": next_host,
            "status": "pending",
            "rule": None,
            "artifact_dir": None,
            "source_host": None,
            "final_url": None,
            "empty_table": None,
            "keyword_count": None,
            "window_label": None,
        },
        {"host": "later.example", "status": "pending", "rule": None},
    ]
    (root / "ledger" / "hosts.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    (root / "ledger" / "checkpoint.json").write_text(
        json.dumps(
            {
                "next_host": next_host,
                "resume_not_before": resume_not_before,
                "stop_kind": stop_kind,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


class SoCoverageTest(unittest.TestCase):
    def test_gate_closed_before_beijing_resume_date(self):
        now = datetime(2026, 9, 4, 16, 30, tzinfo=SHANGHAI)
        self.assertFalse(
            so_coverage.resume_gate_open("2026-09-05", now, stop_kind="quota_exhausted")
        )
        self.assertTrue(
            so_coverage.resume_gate_open(
                "2026-09-05", datetime(2026, 9, 5, 0, 1, tzinfo=SHANGHAI), stop_kind="quota_exhausted"
            )
        )

    def test_cdp_timeout_does_not_close_same_day_gate(self):
        now = datetime(2026, 9, 4, 16, 30, tzinfo=SHANGHAI)
        self.assertTrue(
            so_coverage.resume_gate_open("2026-09-05", now, stop_kind="cdp_timeout")
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_pack(root, stop_kind="cdp_timeout")
            gate = so_coverage.inspect_gate(root, now=now)
            self.assertTrue(gate["gate_open"])
            self.assertEqual(gate["action"], "cover")
            self.assertEqual(gate["next_host"], "livefontgenerator.com")

    def test_quota_checkpoint_is_next_beijing_date_and_active(self):
        now = datetime(2026, 9, 4, 16, 30, tzinfo=SHANGHAI)
        ckpt = so_coverage.build_checkpoint("livefontgenerator.com", "quota_exhausted", now=now)
        self.assertEqual(ckpt["resume_not_before"], "2026-09-05")
        self.assertEqual(ckpt["next_host"], "livefontgenerator.com")
        self.assertEqual(ckpt["stop_kind"], "quota_exhausted")
        self.assertEqual(ckpt["goal_status"], "active")
        self.assertEqual(so_coverage.goal_status_after_stop(), "active")
        quota_action = so_coverage.next_action_for_checkpoint(ckpt)
        self.assertIn("2026-09-05", quota_action)
        self.assertIn("sem_keywords.py", quota_action)
        self.assertIn("do not wait for SIM", quota_action)
        retry_action = so_coverage.next_action_for_checkpoint(
            so_coverage.build_checkpoint("useflippr.com", "cdp_timeout", now=now)
        )
        self.assertIn("without attaching a hung sim tab", retry_action)
        self.assertNotIn("Wait until", retry_action)

    def test_collect_error_result_types_cdp_and_cross_host(self):
        cdp = so_coverage.collect_error_result("useflippr.com", TimeoutError("Runtime.evaluate"))
        self.assertEqual(cdp["kind"], "stop")
        self.assertEqual(cdp["stop_kind"], "cdp_timeout")
        self.assertEqual(cdp["host"], "useflippr.com")
        cross = so_coverage.collect_error_result(
            "useflippr.com",
            RuntimeError("authorized target is not on sim.3ue.co: 'https://dash.3ue.co/'"),
        )
        self.assertEqual(cross["stop_kind"], "cross_host")
        quota = so_coverage.collect_error_result(
            "useflippr.com", RuntimeError("similarweb quota exhausted")
        )
        self.assertEqual(quota["stop_kind"], "quota_exhausted")

    def test_quota_result_leaves_host_pending(self):
        row = {"host": "livefontgenerator.com", "status": "pending", "rule": None}
        result = {
            "kind": "stop",
            "stop_kind": "quota_exhausted",
            "empty_table": False,
            "keywords": [],
        }
        updated = so_coverage.ledger_row_after_result(row, result, None)
        self.assertEqual(updated["status"], "pending")
        with self.assertRaises(ValueError):
            so_coverage.ledger_row_after_result(
                row,
                {"kind": "no_data", "stop_kind": "quota_exhausted", "empty_table": True},
                None,
            )

    def test_captured_and_typed_no_data_update_ledger(self):
        captured = so_coverage.ledger_row_after_result(
            {"host": "a.com", "status": "pending"},
            {
                "kind": "captured",
                "stop_kind": None,
                "empty_table": False,
                "keywords": [{"keyword": "font generator"}],
                "source_host": "sim.3ue.co",
                "final_url": "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/*/999/1m?key=a.com",
                "window_label": "Jul 2026 - Jul 2026",
            },
            "/tmp/a.com",
        )
        self.assertEqual(captured["status"], "captured")
        self.assertEqual(captured["keyword_count"], 1)
        nodata = so_coverage.ledger_row_after_result(
            {"host": "b.com", "status": "pending"},
            {"kind": "no_data", "stop_kind": None, "empty_table": True, "keywords": []},
            "/tmp/b.com",
        )
        self.assertEqual(nodata["status"], "no_data")
        self.assertTrue(nodata["empty_table"])

    def test_check_gate_cli_waits_without_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_pack(root, resume_not_before="2099-01-01")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = so_coverage.main(["--root", str(root), "--check-gate"])
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["action"], "wait")
            self.assertFalse(payload["gate_open"])
            self.assertEqual(payload["resume_not_before"], "2099-01-01")
            self.assertEqual(payload["next_host"], "livefontgenerator.com")
            self.assertEqual(payload["goal_status"], "active")
            self.assertEqual(payload["stop_kind"], "quota_exhausted")
            ledger = (root / "ledger" / "hosts.jsonl").read_text(encoding="utf-8")
            self.assertIn('"status": "pending"', ledger)
            self.assertNotIn('"status": "no_data"', ledger)

    def test_apply_quota_writes_checkpoint_not_no_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_pack(root)
            rows = so_coverage.load_jsonl(root / "ledger" / "hosts.jsonl")
            now = datetime(2026, 9, 4, 16, 40, tzinfo=SHANGHAI)
            result = {
                "kind": "stop",
                "stop_kind": "quota_exhausted",
                "host": "livefontgenerator.com",
                "empty_table": False,
                "keywords": [],
            }
            rows, should_stop, ckpt = so_coverage.apply_and_persist(
                root, rows, "livefontgenerator.com", result, "今日配额已经耗尽", now=now
            )
            self.assertTrue(should_stop)
            self.assertEqual(ckpt["resume_not_before"], "2026-09-05")
            self.assertEqual(ckpt["goal_status"], "active")
            by_host = {row["host"]: row for row in rows}
            self.assertEqual(by_host["livefontgenerator.com"]["status"], "pending")
            capture = json.loads(
                (root / "artifacts" / "search_overview" / "livefontgenerator.com" / "capture.json").read_text()
            )
            self.assertEqual(capture["kind"], "stop")
            self.assertEqual(capture["stop_kind"], "quota_exhausted")

    def test_v2_does_not_change_goal_and_login_requires_intervention(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_write_pack(root,stop_kind="login_required",resume_not_before="2000-01-01")
            before=(root/"GOAL.md").read_bytes()
            buf=io.StringIO()
            with redirect_stdout(buf):
                so_coverage.main(["--root",str(root),"--v2","--check-gate"])
            self.assertEqual(json.loads(buf.getvalue())["action"],"intervention")
            self.assertNotIn("goal_status",json.loads(buf.getvalue()))
            self.assertEqual((root/"GOAL.md").read_bytes(),before)

    def test_success_and_retry_have_separate_immutable_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=so_coverage.persist_artifact(root,"a.com",{"kind":"captured","keywords":[{"keyword":"first"}]},"first raw")
            so_coverage.persist_artifact(root,"a.com",{"kind":"stop","stop_kind":"quota_exhausted"},"second raw")
            artifacts=sorted(first.glob("runs/*/capture.json"))
            self.assertEqual(len(artifacts),2)
            contents=[json.loads(p.read_text()) for p in artifacts]
            self.assertTrue(any(x["kind"]=="captured" for x in contents))
            self.assertTrue(any(Path(x["raw_path"]).read_text()=="first raw" for x in contents))

    def test_v2_checkpoint_does_not_invent_next_day_login_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_write_pack(root)
            rows=so_coverage.load_jsonl(root/"ledger/hosts.jsonl")
            _,_,cp=so_coverage.apply_and_persist(root,rows,"livefontgenerator.com",
                {"kind":"stop","stop_kind":"login_required"},v2=True)
            self.assertIsNone(cp["resume_not_before"])
            self.assertNotIn("goal_status",cp)

    def test_v2_live_entry_preserves_goal_and_reports_partial_pass(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_write_pack(root,stop_kind=None,resume_not_before=None)
            so_coverage.write_jsonl(root/"ledger/hosts.jsonl",[{"host":"a.com","status":"pending"}])
            before=(root/"GOAL.md").read_bytes()
            payload={"kind":"captured","host":"a.com","keywords":[{"keyword":"schedule maker"}],"completeness":"partial"}
            buf=io.StringIO()
            with patch('sw_search_overview.open_mirror_tab',return_value=Mock()),patch('sw_search_overview.collect',return_value=(payload,'raw')),redirect_stdout(buf):
                result=so_coverage.main(["--root",str(root),"--v2","--limit","1"])
            self.assertEqual(result,0)
            output=json.loads(buf.getvalue())
            self.assertEqual(output['action'],'coverage_pass_done')
            self.assertFalse(output['keyword_coverage_complete'])
            self.assertNotIn('goal_status',output)
            self.assertEqual((root/"GOAL.md").read_bytes(),before)


if __name__ == "__main__":
    unittest.main()
