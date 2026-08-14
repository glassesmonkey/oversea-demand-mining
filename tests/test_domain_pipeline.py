#!/usr/bin/env python3
"""数千域名流水线回归：分块、恢复、浏览器队列、模型台账与最终守恒。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import domain_pipeline  # noqa: E402


def clear_fetch(record, _timeout=1):
    return {
        **record,
        "title": f"{record['domain']} product",
        "description": "A sufficiently descriptive product page for deterministic offline testing.",
        "h1": "Product workflow",
        "ctas": ["Start"],
        "pricing_url": f"https://{record['domain']}/pricing",
        "final_url": f"https://{record['domain']}/",
        "fetch_source": "test",
        "evidence_status": "metadata_clear",
    }


def review_payload(task, include_score=False):
    rows = []
    for record in task["records"]:
        row = {
            "domain": record["domain"],
            "product": "Example product",
            "buyer": "Independent professional",
            "job": "Complete a bounded workflow",
            "input_output": "User input to generated result",
            "payment_semantics": "software revenue unknown until separately verified",
            "confidence": "medium",
            "review_status": "classified",
        }
        if include_score:
            row["score"] = 90
        rows.append(row)
    return {"schema_version": 1, "batch_id": task["batch_id"], "records": rows}


class DomainPipelineRegression(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write_domains(self, count, name="domains.txt"):
        path = self.root / name
        path.write_text("\n".join(f"site{i}.example.com" for i in range(count)) + "\n", encoding="utf-8")
        return path

    def write_review(self, payload, name):
        path = self.root / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_2503_domains_create_51_deterministic_context_batches(self):
        source = self.write_domains(2503)
        run = self.root / "run"
        manifest, created = domain_pipeline.initialize_or_resume(
            source, run, chunk_size=50, signal_type="hosted_checkout_referral_traffic",
        )
        self.assertTrue(created)
        self.assertEqual(manifest["ingest"]["valid_unique"], 2503)
        self.assertEqual(manifest["total_batches"], 51)
        self.assertEqual(len(list((run / "batches").glob("*.jsonl"))), 51)
        self.assertEqual(len(domain_pipeline.read_jsonl(run / "batches/batch-000051.jsonl")), 3)
        self.assertEqual(manifest["payment_completion"], "unknown")
        self.assertEqual(manifest["max_browser_attempts"], 2)

        state = domain_pipeline.build_state(run)
        self.assertEqual(state["input_rows"], 2503)
        self.assertEqual(state["header_rows"], 0)
        self.assertEqual(state["duplicate_rows"], 0)

    def test_3000_domains_complete_offline_end_to_end_with_conservation(self):
        source = self.write_domains(3000)
        run = self.root / "run"
        manifest, _created = domain_pipeline.initialize_or_resume(
            source, run, chunk_size=50, signal_type="hosted_checkout_referral_traffic",
        )
        self.assertEqual(manifest["total_batches"], 60)

        domain_pipeline.process_http(run, fetcher=clear_fetch)
        domain_pipeline.ensure_review_tasks(run)
        accepted_batches = 0
        while True:
            task = domain_pipeline.next_review_task(run)
            if task is None:
                break
            accepted_batches += 1
            path = self.write_review(review_payload(task), "current-review.json")
            domain_pipeline.accept_review(run, path)

        state = domain_pipeline.build_state(run)
        self.assertEqual(accepted_batches, 60)
        self.assertEqual(state["valid_unique"], 3000)
        self.assertEqual(state["http_records"], 3000)
        self.assertEqual(state["review_records"], 3000)
        self.assertEqual(state["records_out"], 3000)
        self.assertEqual(state["silent_drop"], 0)
        self.assertTrue(state["workflow_complete"])

        payload = domain_pipeline.export_run(run, self.root / "scale-final.json")
        self.assertEqual(len(payload["records"]), 3000)

    def test_http_resume_skips_atomic_completed_batches(self):
        source = self.write_domains(125)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=50)
        calls = []

        def counted_fetch(record, timeout):
            calls.append(record["domain"])
            return clear_fetch(record, timeout)

        first = domain_pipeline.process_http(run, max_batches=1, fetcher=counted_fetch)
        self.assertEqual(first["http_records"], 50)
        self.assertEqual(first["http_missing"], 75)
        self.assertIsNone(first["silent_drop"])

        second = domain_pipeline.process_http(run, fetcher=counted_fetch)
        self.assertEqual(second["http_records"], 125)
        self.assertEqual(second["http_completed_batches"], 3)
        self.assertEqual(len(calls), 125)
        self.assertTrue(second["evidence_complete"])
        self.assertEqual(second["silent_drop"], 0)

    def test_changed_input_cannot_resume_into_existing_run(self):
        source = self.write_domains(3)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run)
        source.write_text(source.read_text() + "new.example.com\n", encoding="utf-8")
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "input content changed"):
            domain_pipeline.initialize_or_resume(source, run)

    def test_browser_attempt_policy_is_immutable_within_a_run(self):
        source = self.write_domains(2)
        run = self.root / "run"
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "chunk_size must be between"):
            domain_pipeline.initialize_or_resume(source, self.root / "bad-chunk", chunk_size=0)
        for value in (0, 21):
            with self.assertRaisesRegex(
                domain_pipeline.PipelineError, "max_browser_attempts must be between",
            ):
                domain_pipeline.initialize_or_resume(
                    source, self.root / f"bad-attempts-{value}", max_browser_attempts=value,
                )

        domain_pipeline.initialize_or_resume(source, run, max_browser_attempts=3)
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "max_browser_attempts differs"):
            domain_pipeline.initialize_or_resume(source, run, max_browser_attempts=2)

        manifest, created = domain_pipeline.initialize_or_resume(source, run)
        self.assertFalse(created)
        self.assertEqual(manifest["max_browser_attempts"], 3)

        with self.assertRaisesRegex(domain_pipeline.PipelineError, "max_browser_attempts differs"):
            domain_pipeline.process_browser(run, max_attempts=2)

    def test_corrupt_completed_batch_fails_closed_instead_of_refetching(self):
        source = self.write_domains(3)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=2)
        domain_pipeline.process_http(run, max_batches=1, fetcher=clear_fetch)
        payload_path = run / "http/batch-000001.json"
        payload = json.loads(payload_path.read_text())
        payload["records"].pop()
        payload_path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "does not exactly match"):
            domain_pipeline.process_http(run, fetcher=clear_fetch)

    def test_browser_queue_resumes_per_domain_without_repeating_completed_work(self):
        source = self.write_domains(4)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=4)

        def pending_fetch(record, _timeout):
            return {**clear_fetch(record), "evidence_status": "needs_browser"}

        domain_pipeline.process_http(run, fetcher=pending_fetch)
        visited = []

        def fake_browser(records):
            for record in records:
                visited.append(record["domain"])
                yield {**record, "evidence_status": "browser_confirmed", "browser_checked": True}

        first = domain_pipeline.process_browser(run, limit=1, browser_processor=fake_browser)
        self.assertEqual(first["browser_completed"], 1)
        self.assertEqual(first["browser_pending"], 3)
        second = domain_pipeline.process_browser(run, browser_processor=fake_browser)
        self.assertEqual(second["browser_completed"], 4)
        self.assertEqual(second["browser_pending"], 0)
        self.assertEqual(len(visited), 4)
        self.assertEqual(len(set(visited)), 4)

        browser_file = sorted((run / "browser").glob("*.json"))[0]
        corrupted = json.loads(browser_file.read_text())
        corrupted["evidence_status"] = "needs_browser"
        browser_file.write_text(json.dumps(corrupted), encoding="utf-8")
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "invalid browser evidence status"):
            domain_pipeline.build_state(run)

    def test_browser_errors_retry_from_persistent_attempts_then_become_manual_review(self):
        source = self.write_domains(1)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=1)

        def pending_fetch(record, _timeout):
            return {**clear_fetch(record), "evidence_status": "needs_browser"}

        domain_pipeline.process_http(run, fetcher=pending_fetch)
        visits = []

        def failing_browser(records):
            for record in records:
                visits.append(record["domain"])
                yield {
                    **record,
                    "evidence_status": "manual_review",
                    "browser_checked": True,
                    "browser_error": "navigation timeout",
                }

        first = domain_pipeline.process_browser(
            run, max_attempts=2, browser_processor=failing_browser,
        )
        self.assertEqual(first["browser_completed"], 0)
        self.assertEqual(first["browser_pending"], 1)
        self.assertEqual(first["browser_failed_attempts"], 1)

        second = domain_pipeline.process_browser(
            run, max_attempts=2, browser_processor=failing_browser,
        )
        self.assertEqual(second["browser_completed"], 1)
        self.assertEqual(second["browser_pending"], 0)
        self.assertEqual(second["browser_failed_attempts"], 2)
        self.assertEqual(second["evidence_statuses"], {"manual_review": 1})
        self.assertEqual(visits, ["site0.example.com", "site0.example.com"])

    def test_global_browser_session_failure_is_recorded_and_queue_remains_resumable(self):
        source = self.write_domains(1)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=1)

        def pending_fetch(record, _timeout):
            return {**clear_fetch(record), "evidence_status": "needs_browser"}

        domain_pipeline.process_http(run, fetcher=pending_fetch)

        def broken_session(_records):
            raise RuntimeError("CDP connect failed")
            yield  # pragma: no cover

        with self.assertRaisesRegex(domain_pipeline.PipelineIncomplete, "queue preserved"):
            domain_pipeline.process_browser(run, browser_processor=broken_session)
        interrupted = domain_pipeline.build_state(run)
        self.assertEqual(interrupted["browser_pending"], 1)
        self.assertEqual(interrupted["browser_session_failures"], 1)

        def recovered_session(records):
            for record in records:
                yield {**record, "evidence_status": "browser_confirmed", "browser_checked": True}

        recovered = domain_pipeline.process_browser(run, browser_processor=recovered_session)
        self.assertEqual(recovered["browser_pending"], 0)
        self.assertEqual(recovered["browser_completed"], 1)
        self.assertEqual(recovered["browser_session_failures"], 1)

    def test_review_batches_are_bounded_persistent_and_fact_only(self):
        source = self.write_domains(4)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=2)
        domain_pipeline.process_http(run, fetcher=clear_fetch)
        domain_pipeline.ensure_review_tasks(run)

        first = domain_pipeline.next_review_task(run)
        self.assertEqual(first["batch_id"], 1)
        self.assertEqual(len(first["records"]), 2)
        self.assertLess(
            len(json.dumps(first, ensure_ascii=False).encode("utf-8")),
            domain_pipeline.MAX_REVIEW_TASK_BYTES,
        )
        forbidden = review_payload(first, include_score=True)
        forbidden_path = self.write_review(forbidden, "forbidden.json")
        with self.assertRaisesRegex(domain_pipeline.PipelineError, "fact-only boundary"):
            domain_pipeline.accept_review(run, forbidden_path)

        accepted_path = self.write_review(review_payload(first), "review-1.json")
        state = domain_pipeline.accept_review(run, accepted_path)
        self.assertEqual(state["review_records"], 2)
        self.assertEqual(domain_pipeline.next_review_task(run)["batch_id"], 2)

    def test_complete_reviews_merge_to_one_conserved_export(self):
        source = self.write_domains(5)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(
            source, run, chunk_size=2, signal_type="hosted_checkout_referral_traffic",
        )
        domain_pipeline.process_http(run, fetcher=clear_fetch)
        domain_pipeline.ensure_review_tasks(run)
        while True:
            task = domain_pipeline.next_review_task(run)
            if task is None:
                break
            path = self.write_review(review_payload(task), f"review-{task['batch_id']}.json")
            domain_pipeline.accept_review(run, path)

        state = domain_pipeline.build_state(run)
        self.assertTrue(state["workflow_complete"])
        self.assertEqual(state["valid_unique"], 5)
        self.assertEqual(state["records_out"], 5)
        self.assertEqual(state["review_records"], 5)
        self.assertEqual(state["silent_drop"], 0)

        out = self.root / "final.json"
        payload = domain_pipeline.export_run(run, out)
        self.assertEqual(len(payload["records"]), 5)
        self.assertTrue(all("review" in row for row in payload["records"]))
        self.assertEqual(payload["payment_completion"], "unknown")

    def test_export_refuses_an_explicitly_incomplete_run(self):
        source = self.write_domains(3)
        run = self.root / "run"
        domain_pipeline.initialize_or_resume(source, run, chunk_size=2)
        domain_pipeline.process_http(run, max_batches=1, fetcher=clear_fetch)
        with self.assertRaises(domain_pipeline.PipelineIncomplete):
            domain_pipeline.export_run(run, self.root / "premature.json")


if __name__ == "__main__":
    unittest.main(verbosity=2)
