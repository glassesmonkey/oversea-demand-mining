#!/usr/bin/env python3
"""CLI contract tests for the normalized evidence-ledger validator."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest


HERE = os.path.dirname(os.path.abspath(__file__))
VALIDATOR = os.path.join(os.path.dirname(HERE), "scripts", "validate_evidence.py")
WORKFLOW_IDS = [
    "WF01_ASSOC_MEMBERSHIP_ADMIN",
    "WF02_NONCLINICAL_LAB_SAMPLE_ADMIN",
    "WF03_AGRI_INPUT_FIELD_RENEWAL_ADMIN",
    "WF04_AUTO_SERVICE_PARTS_ADMIN",
    "WF05_PET_BOARDING_GROOMING_VAX_ADMIN",
    "WF06_CHILDCARE_ATTENDANCE_SUBSIDY_BILLING",
]
INITIAL_RUN_ID = "m3r5-initial-20260811"
SWEEP_IDS = [
    "m3r5-sweep-01-role-system-synonyms",
    "m3r5-sweep-02-artifact-exception-synonyms",
]
SOURCE_MATRIX = [
    ("paid_task", "freelancer"),
    ("paid_task", "guru"),
    ("paid_task", "peopleperhour"),
    ("paid_task", "upwork"),
    ("paid_task", "fiverr"),
    ("hiring", "linkedin"),
    ("hiring", "indeed"),
    ("hiring", "vertical_hiring"),
    ("corroboration", "product"),
    ("corroboration", "tutorial"),
    ("corroboration", "community"),
]


def valid_ledger():
    workflows = []
    for workflow_index, workflow_id in enumerate(WORKFLOW_IDS):
        signals = []
        events = []
        for row in range(34):
            if row < 10:
                source_category = "paid_task"
                platform = ("freelancer", "guru", "peopleperhour")[row % 3]
                buyer_group = {
                    "status": "available",
                    "key": f"flb_{workflow_index:02x}{row:014x}",
                }
            elif row < 20:
                source_category = "hiring"
                platform = ("linkedin", "indeed", "vertical_hiring")[row % 3]
                buyer_group = {"status": "not_applicable", "key": None}
            elif row < 30:
                source_category = "corroboration"
                platform = ("product", "tutorial", "community")[row % 3]
                buyer_group = {"status": "not_applicable", "key": None}
            elif row == 30:
                source_category, platform = "corroboration", "product"
                buyer_group = {"status": "not_applicable", "key": None}
            elif row == 31:
                source_category, platform = "hiring", "linkedin"
                buyer_group = {"status": "not_applicable", "key": None}
            elif row == 32:
                source_category, platform = "corroboration", "tutorial"
                buyer_group = {"status": "not_applicable", "key": None}
            else:
                source_category, platform = "hiring", "indeed"
                buyer_group = {"status": "not_applicable", "key": None}
            run_id = (
                INITIAL_RUN_ID
                if row < 30
                else SWEEP_IDS[0] if row < 32 else SWEEP_IDS[1]
            )
            event_id = f"evt-{workflow_index}-{row}"
            cluster_id = f"cluster-{workflow_index}-{row}"
            evidence_url = f"https://evidence.example/{workflow_index}/{row}"
            signals.append({
                "signal_id": f"sig-{workflow_index}-{row}",
                "cluster_id": cluster_id,
                "run_id": run_id,
                "source_category": source_category,
                "platform": platform,
                "source_url": evidence_url,
                "observed_at": (
                    "2026-08-10" if run_id == INITIAL_RUN_ID else "2026-08-11"
                ),
                "event_id": event_id,
            })
            event = {
                "event_id": event_id,
                "cluster_id": cluster_id,
                "event_date": "2026-08-10",
                "canonical_job": {
                    "trigger": f"trigger {workflow_index}-{row}",
                    "input": "structured record",
                    "verifiable_output": f"verified output {workflow_index}-{row}",
                },
                "buyer_group": buyer_group,
            }
            if source_category == "paid_task":
                event["listing_budget"] = {
                    "status": "available",
                    "value": "USD 100-500",
                    "evidence_url": evidence_url,
                }
                event["payment_evidence"] = (
                    {
                        "status": "available",
                        "kind": "historical_spend",
                        "value": "USD 10,301 spent",
                        "evidence_url": evidence_url,
                    }
                    if row == 0
                    else {
                        "status": "unavailable",
                        "code": "payment_evidence_unavailable",
                        "evidence_url": evidence_url,
                    }
                )
            events.append(event)
        source_counts = {
            pair: sum(
                signal["run_id"] == INITIAL_RUN_ID
                and
                signal["source_category"] == pair[0]
                and signal["platform"] == pair[1]
                for signal in signals
            )
            for pair in SOURCE_MATRIX
        }
        source_coverage = [
            {
                "source_category": source_category,
                "platform": platform,
                "status": "observed",
                "run_id": INITIAL_RUN_ID,
                "observed_at": "2026-08-10",
                "evidence_url": (
                    f"https://evidence.example/coverage/{workflow_index}/{platform}"
                ),
                "result_count": source_counts[(source_category, platform)],
            }
            for source_category, platform in SOURCE_MATRIX
        ]
        clusters = [
            {
                "cluster_id": event["cluster_id"],
                "canonical_job": dict(event["canonical_job"]),
                "signal_ids": [
                    next(
                        signal["signal_id"]
                        for signal in signals
                        if signal["event_id"] == event["event_id"]
                    )
                ],
                "event_ids": [event["event_id"]],
                "status": "stopped",
                "stop_reason": {
                    "code": "single_normalized_event",
                    "detail": "Only one normalized event supports this canonical job.",
                },
                "stop_evidence_urls": [
                    next(
                        signal["source_url"]
                        for signal in signals
                        if signal["event_id"] == event["event_id"]
                    )
                ],
            }
            for event in events
        ]
        workflows.append({
            "workflow_id": workflow_id,
            "raw_signals": signals,
            "events": events,
            "clusters": clusters,
            "source_coverage": source_coverage,
            "counts": {
                "raw_signals": 34,
                "canonical_events": 34,
                "distinct_buyers": 10,
            },
        })
    sweeps = []
    for sweep_index, sweep_id in enumerate(SWEEP_IDS):
        coverage_records = []
        for workflow_index, workflow in enumerate(workflows):
            for source_category, platform in SOURCE_MATRIX:
                matching = [
                    signal
                    for signal in workflow["raw_signals"]
                    if signal["run_id"] == sweep_id
                    and signal["source_category"] == source_category
                    and signal["platform"] == platform
                ]
                coverage_records.append({
                    "workflow_id": workflow["workflow_id"],
                    "source_category": source_category,
                    "platform": platform,
                    "status": "observed",
                    "observed_at": "2026-08-11",
                    "evidence_url": (
                        "https://evidence.example/sweeps/"
                        f"{sweep_index + 1}/{workflow_index}/{platform}"
                    ),
                    "result_count": len(matching),
                    "new_signal_ids": [signal["signal_id"] for signal in matching],
                })
        sweeps.append({
            "sweep_id": sweep_id,
            "sequence": sweep_index + 1,
            "started_at": (
                "2026-08-11T13:00:00Z"
                if sweep_index == 0
                else "2026-08-11T15:00:00Z"
            ),
            "completed_at": (
                "2026-08-11T14:00:00Z"
                if sweep_index == 0
                else "2026-08-11T16:00:00Z"
            ),
            "workflow_ids": list(WORKFLOW_IDS),
            "coverage_records": coverage_records,
            "new_provisional_clusters": [],
        })
    return {
        "schema_version": 1,
        "outcome": "scoped_saturation",
        "as_of": "2026-08-11",
        "lookback_days": 90,
        "initial_matrix_completed_at": "2026-08-11T12:00:00Z",
        "workflows": workflows,
        "targeted_searches": [],
        "sweeps": sweeps,
        "counts": {
            "raw_signals": 204,
            "canonical_events": 204,
            "distinct_buyers": 60,
        },
    }


def merge_first_two_paid_events(ledger):
    workflow = ledger["workflows"][0]
    first, second = workflow["events"][:2]
    first_cluster = workflow["clusters"][0]
    second_cluster = workflow["clusters"][1]
    second["canonical_job"] = dict(first["canonical_job"])
    second["cluster_id"] = first_cluster["cluster_id"]
    second_signal = next(
        signal
        for signal in workflow["raw_signals"]
        if signal["event_id"] == second["event_id"]
    )
    second_signal["cluster_id"] = first_cluster["cluster_id"]
    first_cluster["event_ids"].append(second["event_id"])
    first_cluster["signal_ids"].append(second_signal["signal_id"])
    first_cluster["stop_reason"] = {
        "code": "near_gate_search_exhausted",
        "detail": "Targeted search found no third verifiable direct paid buyer.",
    }
    first_cluster["stop_evidence_urls"].append(second_signal["source_url"])
    workflow["clusters"].remove(second_cluster)
    return first, second


class EvidenceValidatorCliTest(unittest.TestCase):
    def run_validator(self, ledger):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(ledger, handle)
            completed = subprocess.run(
                [sys.executable, VALIDATOR, path],
                check=False,
                capture_output=True,
                text=True,
            )
        return completed

    def run_validator_text(self, raw):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(raw)
            completed = subprocess.run(
                [sys.executable, VALIDATOR, path],
                check=False,
                capture_output=True,
                text=True,
            )
        return completed

    def test_incomplete_ledger_fails_with_structured_errors(self):
        completed = self.run_validator({})

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["schema_version"], 1)
        self.assertIn(
            "ledger.schema_version.invalid",
            {error["code"] for error in payload["errors"]},
        )
        self.assertTrue(
            all({"code", "path", "message"} <= set(error) for error in payload["errors"])
        )

    def test_invalid_json_is_a_structured_input_error(self):
        completed = self.run_validator_text('{"schema_version":')

        self.assertEqual(completed.returncode, 2)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["errors"][0]["code"], "input.json.invalid")
        self.assertEqual(payload["errors"][0]["path"], "$")

    def test_type_malformed_ledger_still_returns_structured_validation_errors(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["workflow_id"] = []

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn(
            "coverage.workflow_set.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_nested_type_errors_fail_closed_without_a_traceback(self):
        ledger = valid_ledger()
        ledger["targeted_searches"] = [{
            "workflow_id": WORKFLOW_IDS[0],
            "canonical_job": {},
            "direct_paid_buyer_keys": [{}, {}],
        }]

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["errors"][0]["code"], "ledger.structure.invalid")
        self.assertNotIn("Traceback", completed.stderr)

    def test_complete_six_workflow_ledger_passes(self):
        completed = self.run_validator(valid_ledger())

        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(
            payload["summary"],
            {
                "canonical_events": 204,
                "distinct_buyers": 60,
                "raw_signals": 204,
                "workflows": 6,
            },
        )

    def test_validator_is_explicitly_scoped_to_saturation_ledgers(self):
        ledger = valid_ledger()
        ledger["outcome"] = "budget_candidate"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "ledger.outcome.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_raw_buyer_identity_fields_are_rejected_at_any_depth(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["raw_signals"][0]["capture"] = {
            "owner_info": {"owner_id_new": "must-not-persist"}
        }

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        identity_errors = [
            error for error in payload["errors"]
            if error["code"] == "ledger.sensitive_identity.present"
        ]
        self.assertEqual(len(identity_errors), 2)
        self.assertTrue(all("capture" in error["path"] for error in identity_errors))

    def test_frozen_six_workflow_set_cannot_be_shrunk_or_replaced(self):
        ledger = valid_ledger()
        ledger["workflows"].pop()
        ledger["workflows"][0]["workflow_id"] = "easier_replacement"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        error = next(
            item for item in payload["errors"]
            if item["code"] == "coverage.workflow_set.invalid"
        )
        self.assertEqual(error["path"], "$.workflows")

    def test_each_workflow_requires_between_30_and_50_raw_signals(self):
        ledger = valid_ledger()
        for _ in range(5):
            ledger["workflows"][0]["raw_signals"].pop()
        extra = dict(ledger["workflows"][1]["raw_signals"][0])
        for index in range(21):
            row = dict(extra)
            row["signal_id"] = f"extra-{index}"
            row["source_url"] = f"https://evidence.example/extra/{index}"
            ledger["workflows"][1]["raw_signals"].append(row)

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        count_errors = [
            error for error in payload["errors"]
            if error["code"] == "coverage.raw_signal_count.out_of_range"
        ]
        self.assertEqual(len(count_errors), 2)

    def test_each_workflow_requires_all_three_source_categories(self):
        ledger = valid_ledger()
        for signal in ledger["workflows"][0]["raw_signals"]:
            if signal["source_category"] == "corroboration":
                signal["source_category"] = "hiring"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        errors = [
            error for error in payload["errors"]
            if error["code"] == "coverage.source_categories.incomplete"
        ]
        self.assertEqual(len(errors), 1)
        self.assertIn("workflows[0]", errors[0]["path"])

    def test_initial_run_itself_needs_thirty_signals_and_all_three_categories(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        for signal in workflow["raw_signals"][:10]:
            signal["run_id"] = SWEEP_IDS[0]
            signal["observed_at"] = "2026-08-11"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "coverage.initial_signal_set.incomplete",
            {error["code"] for error in payload["errors"]},
        )

    def test_initial_signal_cannot_postdate_initial_matrix_completion(self):
        ledger = valid_ledger()
        ledger["initial_matrix_completed_at"] = "2026-08-10T12:00:00Z"
        ledger["workflows"][0]["raw_signals"][0]["observed_at"] = "2026-08-11"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.initial_time.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_initial_signal_date_uses_completion_timestamp_explicit_offset(self):
        ledger = valid_ledger()
        ledger["as_of"] = "2026-08-12"
        ledger["initial_matrix_completed_at"] = "2026-08-12T00:28:57+08:00"
        ledger["workflows"][0]["raw_signals"][0]["observed_at"] = "2026-08-12"
        ledger["sweeps"][0]["started_at"] = "2026-08-11T17:00:00Z"
        ledger["sweeps"][0]["completed_at"] = "2026-08-11T18:00:00Z"
        ledger["sweeps"][1]["started_at"] = "2026-08-11T19:00:00Z"
        ledger["sweeps"][1]["completed_at"] = "2026-08-11T20:00:00Z"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 0, completed.stdout)

    def test_initial_source_coverage_requires_each_frozen_source_exactly_once(self):
        ledger = valid_ledger()
        coverage = ledger["workflows"][0]["source_coverage"]
        coverage[-1] = dict(coverage[0])

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "coverage.initial_matrix.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_initial_coverage_metadata_is_not_an_empty_pass_marker(self):
        ledger = valid_ledger()
        coverage = ledger["workflows"][0]["source_coverage"]
        coverage[0]["run_id"] = "ad-hoc"
        coverage[1]["observed_at"] = "2026-05-12"
        coverage[2]["evidence_url"] = ""
        coverage[3]["result_count"] = -1

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        errors = [
            error
            for error in payload["errors"]
            if error["code"] == "coverage.initial_record.invalid"
        ]
        self.assertEqual(len(errors), 4)

    def test_canonical_event_requires_trigger_input_and_verifiable_output(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["events"][0]["canonical_job"]["trigger"] = "  "

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        error = next(
            item for item in payload["errors"]
            if item["code"] == "event.canonical_job.invalid"
        )
        self.assertIn("events[0].canonical_job", error["path"])

    def test_every_event_is_uniquely_decided_by_a_stopped_cluster(self):
        ledger = valid_ledger()
        clusters = ledger["workflows"][0]["clusters"]
        clusters.pop(0)
        clusters[0]["status"] = "open"
        clusters[0]["stop_reason"] = {"code": "", "detail": ""}
        clusters[0]["stop_evidence_urls"] = []
        clusters[1]["event_ids"].append(clusters[0]["event_ids"][0])
        clusters[1]["signal_ids"].append(clusters[0]["signal_ids"][0])

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("cluster.event_membership.invalid", codes)
        self.assertIn("cluster.signal_membership.invalid", codes)
        self.assertIn("cluster.decision.invalid", codes)

    def test_event_bearing_signal_cannot_cross_cluster_boundaries(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        first_signal, second_signal = workflow["raw_signals"][:2]
        first_cluster, second_cluster = workflow["clusters"][:2]
        first_signal["cluster_id"], second_signal["cluster_id"] = (
            second_signal["cluster_id"],
            first_signal["cluster_id"],
        )
        first_cluster["signal_ids"], second_cluster["signal_ids"] = (
            second_cluster["signal_ids"],
            first_cluster["signal_ids"],
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "cluster.signal_event_mismatch",
            {error["code"] for error in payload["errors"]},
        )

    def test_same_canonical_job_cannot_be_split_across_clusters(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        workflow["events"][1]["canonical_job"] = dict(
            workflow["events"][0]["canonical_job"]
        )
        workflow["clusters"][1]["canonical_job"] = dict(
            workflow["clusters"][0]["canonical_job"]
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "cluster.canonical_duplicate",
            {error["code"] for error in payload["errors"]},
        )

    def test_canonical_events_must_be_inside_the_frozen_90_day_window(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["events"][0]["event_date"] = "2026-05-13"
        ledger["workflows"][0]["events"][1]["event_date"] = "2026-05-12"
        ledger["workflows"][0]["events"][2]["event_date"] = "2026-08-12"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        date_errors = [
            error for error in payload["errors"]
            if error["code"] == "event.date.out_of_window"
        ]
        self.assertEqual(len(date_errors), 2)

    def test_only_pseudonymous_available_buyers_are_counted(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["events"][0]["buyer_group"] = {
            "status": "buyer_identity_unavailable",
            "key": None,
        }
        ledger["workflows"][0]["events"][1]["buyer_group"] = {
            "status": "available",
            "key": "987654321",
        }

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["summary"]["distinct_buyers"], 58)
        key_errors = [
            error for error in payload["errors"]
            if error["code"] == "buyer.key.invalid"
        ]
        self.assertEqual(len(key_errors), 1)

    def test_paid_events_keep_listing_budget_and_payment_evidence_separate(self):
        ledger = valid_ledger()
        paid_events = ledger["workflows"][0]["events"][:10]
        paid_events[0].pop("listing_budget")
        paid_events[1].pop("payment_evidence")
        paid_events[2]["payment_evidence"] = {
            "status": "unavailable",
            "evidence_url": "https://evidence.example/0/2",
        }

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("event.listing_budget.invalid", codes)
        self.assertIn("event.payment_evidence.invalid", codes)

    def test_signal_identity_url_and_event_links_cannot_inflate_counts(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[1]["signal_id"] = signals[0]["signal_id"]
        signals[1]["source_url"] = (
            "HTTPS://EVIDENCE.EXAMPLE/0/0/?utm_source=duplicate#fragment"
        )
        signals[2]["event_id"] = "missing-event"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertTrue({
            "signal.id.duplicate",
            "signal.source_url.duplicate",
            "signal.event_reference.invalid",
            "event.unreferenced",
        } <= codes)

    def test_indeed_viewjob_identity_preserves_distinct_jk_values(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[0]["source_url"] = (
            "https://www.indeed.com/viewjob?jk=8ed9eaa8e05ff162&utm_source=test"
        )
        signals[1]["source_url"] = (
            "https://www.indeed.com/viewjob?from=search&jk=a520da44a6055f2a"
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 0, completed.stdout)

    def test_indeed_viewjob_tracking_and_mobile_paths_do_not_inflate_urls(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[0]["source_url"] = (
            "https://www.indeed.com/viewjob?jk=8ed9eaa8e05ff162&utm_source=test"
        )
        signals[1]["source_url"] = (
            "https://ca.indeed.com/m/viewjob?from=search&jk=8ed9eaa8e05ff162"
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.source_url.duplicate",
            {error["code"] for error in payload["errors"]},
        )

    def test_newagtalk_thread_identity_preserves_distinct_tid_values(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[0]["source_url"] = (
            "https://talk.newagtalk.com/forums/thread-view.asp?"
            "mid=111&tid=900000001&DisplayType=flat"
        )
        signals[1]["source_url"] = (
            "https://talk.newagtalk.com/forums/thread-view.asp?"
            "setCookie=1&tid=900000002&mid=222"
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 0, completed.stdout)

    def test_newagtalk_mid_and_display_options_do_not_inflate_one_thread(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[0]["source_url"] = (
            "https://talk.newagtalk.com/forums/thread-view.asp?"
            "tid=900000001&mid=111"
        )
        signals[1]["source_url"] = (
            "https://talk.newagtalk.com/forums/thread-view.asp?"
            "DisplayType=flat&setCookie=1&tid=900000001&mid=222"
        )

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1, completed.stdout)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.source_url.duplicate",
            {error["code"] for error in payload["errors"]},
        )

    def test_newagtalk_thread_route_requires_one_positive_numeric_tid(self):
        invalid_urls = (
            "https://talk.newagtalk.com/forums/thread-view.asp?mid=111",
            "https://talk.newagtalk.com/forums/thread-view.asp?tid=0",
            "https://talk.newagtalk.com/forums/thread-view.asp?tid=abc",
            "https://talk.newagtalk.com/forums/thread-view.asp?tid=1&tid=2",
        )
        for source_url in invalid_urls:
            with self.subTest(source_url=source_url):
                ledger = valid_ledger()
                ledger["workflows"][0]["raw_signals"][0]["source_url"] = source_url

                completed = self.run_validator(ledger)

                self.assertEqual(completed.returncode, 1, completed.stdout)
                payload = json.loads(completed.stdout)
                self.assertIn(
                    "signal.source_url.invalid",
                    {error["code"] for error in payload["errors"]},
                )

    def test_signal_source_fields_and_observation_date_are_validated(self):
        ledger = valid_ledger()
        signals = ledger["workflows"][0]["raw_signals"]
        signals[0]["source_category"] = "marketplace"
        signals[0]["platform"] = ""
        signals[1]["observed_at"] = "2026-05-12"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("signal.source.invalid", codes)
        self.assertIn("signal.observed_at.out_of_window", codes)

    def test_every_raw_signal_belongs_to_a_frozen_run(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["raw_signals"][0]["run_id"] = "ad-hoc-run"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.run_id.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_raw_signals_cannot_escape_the_frozen_source_matrix(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["raw_signals"][0]["platform"] = "random_board"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.source.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_non_event_signal_cannot_turn_observed_at_into_a_fake_event_date(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        signal = workflow["raw_signals"][0]
        event = workflow["events"].pop(0)
        cluster = workflow["clusters"][0]
        signal["platform"] = "fiverr"
        signal["event_id"] = None
        signal["non_event_reason"] = "seller_supply_artifact"
        cluster["event_ids"] = []
        cluster["stop_reason"] = {
            "code": "seller_supply_artifact",
            "detail": "Seller supply is price context, not a buyer demand event.",
        }
        self.assertEqual(event["event_id"], "evt-0-0")
        freelancer = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "freelancer"
        )
        fiverr = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "fiverr"
        )
        freelancer["result_count"] -= 1
        fiverr["result_count"] = 1
        workflow["counts"]["canonical_events"] = 33
        workflow["counts"]["distinct_buyers"] = 9
        ledger["counts"]["canonical_events"] = 203
        ledger["counts"]["distinct_buyers"] = 59

        valid_non_event = self.run_validator(ledger)

        cheating = valid_ledger()
        cheating["workflows"][0]["raw_signals"][0]["non_event_reason"] = (
            "publication_date_unavailable"
        )
        cheating["workflows"][0]["counts"]["canonical_events"] = 33
        cheating["workflows"][0]["counts"]["distinct_buyers"] = 9
        cheating["counts"]["canonical_events"] = 203
        cheating["counts"]["distinct_buyers"] = 59
        fake_event = self.run_validator(cheating)

        self.assertEqual(valid_non_event.returncode, 0, valid_non_event.stdout)
        valid_payload = json.loads(valid_non_event.stdout)
        self.assertEqual(valid_payload["summary"]["canonical_events"], 203)
        self.assertEqual(valid_payload["summary"]["distinct_buyers"], 59)
        self.assertEqual(fake_event.returncode, 1)
        fake_payload = json.loads(fake_event.stdout)
        self.assertEqual(fake_payload["summary"]["canonical_events"], 203)
        self.assertEqual(fake_payload["summary"]["distinct_buyers"], 59)
        self.assertIn(
            "signal.event_semantics.invalid",
            {error["code"] for error in fake_payload["errors"]},
        )

    def test_outside_p90d_artifact_can_remain_a_typed_non_event(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        signal = workflow["raw_signals"][0]
        event = workflow["events"].pop(0)
        cluster = workflow["clusters"][0]
        signal["event_id"] = None
        signal["non_event_reason"] = "outside_p90d"
        cluster["event_ids"] = []
        cluster["stop_reason"] = {
            "code": "outside_p90d",
            "detail": "The artifact is real but predates the frozen event window.",
        }
        workflow["counts"]["canonical_events"] = 33
        workflow["counts"]["distinct_buyers"] = 9
        ledger["counts"]["canonical_events"] = 203
        ledger["counts"]["distinct_buyers"] = 59
        self.assertEqual(event["event_id"], "evt-0-0")

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["summary"]["canonical_events"], 203)
        self.assertEqual(payload["summary"]["distinct_buyers"], 59)

    def test_declared_deduplicated_counts_must_match_computed_evidence(self):
        ledger = valid_ledger()
        ledger["workflows"][0]["counts"] = {
            "raw_signals": 35,
            "canonical_events": 33,
            "distinct_buyers": 9,
        }
        ledger["counts"] = {
            "raw_signals": 205,
            "canonical_events": 203,
            "distinct_buyers": 59,
        }

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        count_errors = [
            error for error in payload["errors"]
            if error["code"] == "counts.mismatch"
        ]
        self.assertEqual(len(count_errors), 6)

    def test_two_full_matrix_sweeps_must_follow_initial_matrix_in_order(self):
        ledger = valid_ledger()
        ledger["sweeps"][0]["workflow_ids"].pop()
        ledger["sweeps"][0]["started_at"] = "2026-08-11T11:00:00Z"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("sweep.workflow_set.invalid", codes)
        self.assertIn("sweep.order.invalid", codes)

    def test_sweeps_require_frozen_ids_and_six_by_eleven_coverage(self):
        ledger = valid_ledger()
        ledger["sweeps"][0]["sweep_id"] = "sweep-1"
        ledger["sweeps"][0]["coverage_records"].pop()

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("sweep.id.invalid", codes)
        self.assertIn("sweep.coverage_matrix.invalid", codes)

    def test_sweep_observations_must_fall_inside_the_declared_sweep(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        sweep_signal = next(
            signal
            for signal in workflow["raw_signals"]
            if signal["run_id"] == SWEEP_IDS[0]
        )
        sweep_signal["observed_at"] = "2026-08-10"
        coverage = next(
            record
            for record in ledger["sweeps"][0]["coverage_records"]
            if sweep_signal["signal_id"] in record["new_signal_ids"]
        )
        coverage["observed_at"] = "2026-08-10"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("sweep.coverage_time.invalid", codes)
        self.assertIn("signal.sweep_time.invalid", codes)

    def test_sweep_records_validate_metadata_counts_and_signal_references(self):
        ledger = valid_ledger()
        records = ledger["sweeps"][0]["coverage_records"]
        positive = next(
            record
            for record in records
            if record["workflow_id"] == WORKFLOW_IDS[0]
            and record["platform"] == "product"
        )
        self.assertEqual(positive["result_count"], 1)
        positive["new_signal_ids"] = []

        zero = next(
            record
            for record in records
            if record["workflow_id"] == WORKFLOW_IDS[0]
            and record["platform"] == "freelancer"
        )
        self.assertEqual(zero["result_count"], 0)
        zero["new_signal_ids"] = ["missing-signal"]

        metadata = next(
            record
            for record in records
            if record["workflow_id"] == WORKFLOW_IDS[0]
            and record["platform"] == "guru"
        )
        metadata["observed_at"] = "2026-05-12"

        blocked = next(
            record
            for record in records
            if record["workflow_id"] == WORKFLOW_IDS[0]
            and record["platform"] == "fiverr"
        )
        blocked["status"] = "typed_blocked"

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        codes = {error["code"] for error in payload["errors"]}
        self.assertIn("sweep.coverage_record.invalid", codes)
        self.assertIn("sweep.result_count.mismatch", codes)
        self.assertIn("sweep.signal_reference.invalid", codes)

    def test_every_signal_created_by_a_sweep_is_covered_once(self):
        ledger = valid_ledger()
        product = next(
            record
            for record in ledger["sweeps"][0]["coverage_records"]
            if record["workflow_id"] == WORKFLOW_IDS[0]
            and record["platform"] == "product"
        )
        product["result_count"] = 0
        product["new_signal_ids"] = []

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "sweep.signal_coverage.incomplete",
            {error["code"] for error in payload["errors"]},
        )

    def test_new_three_buyer_cluster_in_a_sweep_blocks_saturation(self):
        ledger = valid_ledger()
        ledger["sweeps"][1]["new_provisional_clusters"] = [{
            "canonical_job": {
                "trigger": "invoice rejected",
                "input": "billing exception",
                "verifiable_output": "accepted correction file",
            },
            "direct_paid_buyer_keys": [
                "flb_aaaaaaaaaaaaaaaa",
                "guru_bbbbbbbbbbbbbbbb",
                "pph_cccccccccccccccc",
            ],
        }]

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "sweep.new_provisional_cluster.present",
            {error["code"] for error in payload["errors"]},
        )

    def test_two_paid_buyer_near_gate_requires_targeted_search(self):
        ledger = valid_ledger()
        merge_first_two_paid_events(ledger)

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "cluster.targeted_search.missing",
            {error["code"] for error in payload["errors"]},
        )

    def test_targeted_search_needs_auditable_completion_evidence(self):
        ledger = valid_ledger()
        events = merge_first_two_paid_events(ledger)
        buyer_keys = [events[0]["buyer_group"]["key"], events[1]["buyer_group"]["key"]]
        ledger["targeted_searches"] = [{
            "workflow_id": WORKFLOW_IDS[0],
            "canonical_job": dict(events[0]["canonical_job"]),
            "status": "completed",
            "completed_at": "2026-08-11T12:30:00Z",
            "direct_paid_buyer_keys": buyer_keys,
            "evidence_urls": [],
            "stopping_reason": "",
        }]

        incomplete = self.run_validator(ledger)

        complete_ledger = copy.deepcopy(ledger)
        complete_ledger["targeted_searches"][0]["evidence_urls"] = [
            "https://evidence.example/targeted/association-search"
        ]
        complete_ledger["targeted_searches"][0]["stopping_reason"] = (
            "No third distinct buyer after querying the frozen paid-task sources."
        )
        complete = self.run_validator(complete_ledger)

        self.assertEqual(incomplete.returncode, 1)
        incomplete_payload = json.loads(incomplete.stdout)
        self.assertIn(
            "targeted_search.evidence.invalid",
            {error["code"] for error in incomplete_payload["errors"]},
        )
        self.assertEqual(complete.returncode, 0, complete.stdout + complete.stderr)

    def test_zero_observation_is_not_a_blocker_and_blocked_sources_need_a_code(self):
        ledger = valid_ledger()
        coverage = ledger["workflows"][0]["source_coverage"]
        upwork = next(record for record in coverage if record["platform"] == "upwork")
        upwork["result_count"] = 0
        observed_zero = self.run_validator(ledger)

        blocked_ledger = copy.deepcopy(ledger)
        fiverr = next(
            record
            for record in blocked_ledger["workflows"][0]["source_coverage"]
            if record["platform"] == "fiverr"
        )
        fiverr["status"] = "typed_blocked"
        fiverr["result_count"] = 0
        invalid_blocker = self.run_validator(blocked_ledger)

        fiverr["code"] = "login_required"
        valid_blocker = self.run_validator(blocked_ledger)

        self.assertEqual(observed_zero.returncode, 0, observed_zero.stdout)
        self.assertEqual(invalid_blocker.returncode, 1)
        invalid_payload = json.loads(invalid_blocker.stdout)
        self.assertIn(
            "coverage.initial_record.invalid",
            {error["code"] for error in invalid_payload["errors"]},
        )
        self.assertEqual(valid_blocker.returncode, 0, valid_blocker.stdout)

    def test_only_paid_task_events_can_contribute_direct_buyer_keys(self):
        ledger = valid_ledger()
        events = ledger["workflows"][0]["events"]
        events[0]["buyer_group"] = {"status": "not_applicable", "key": None}
        events[10]["buyer_group"] = {
            "status": "available",
            "key": "actor_dddddddddddddddd",
        }

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["summary"]["distinct_buyers"], 59)
        self.assertIn(
            "buyer.status.invalid_for_source",
            {error["code"] for error in payload["errors"]},
        )

    def test_fiverr_seller_offer_never_contributes_a_direct_buyer(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        workflow["raw_signals"][0]["platform"] = "fiverr"
        freelancer_coverage = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "freelancer"
        )
        fiverr_coverage = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "fiverr"
        )
        freelancer_coverage["result_count"] -= 1
        fiverr_coverage["result_count"] = 1

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["summary"]["distinct_buyers"], 59)
        self.assertIn(
            "buyer.status.invalid_for_source",
            {error["code"] for error in payload["errors"]},
        )

    def test_fiverr_signals_must_remain_non_event_seller_supply_artifacts(self):
        ledger = valid_ledger()
        workflow = ledger["workflows"][0]
        signal = workflow["raw_signals"][0]
        signal["platform"] = "fiverr"
        workflow["events"][0]["buyer_group"] = {
            "status": "not_applicable",
            "key": None,
        }
        freelancer_coverage = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "freelancer"
        )
        fiverr_coverage = next(
            record
            for record in workflow["source_coverage"]
            if record["platform"] == "fiverr"
        )
        freelancer_coverage["result_count"] -= 1
        fiverr_coverage["result_count"] = 1
        workflow["counts"]["distinct_buyers"] = 9
        ledger["counts"]["distinct_buyers"] = 59

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertIn(
            "signal.fiverr_role.invalid",
            {error["code"] for error in payload["errors"]},
        )

    def test_same_buyer_same_job_same_day_is_one_canonical_event(self):
        ledger = valid_ledger()
        events = ledger["workflows"][0]["events"]
        events[1]["canonical_job"] = dict(events[0]["canonical_job"])
        events[1]["buyer_group"] = dict(events[0]["buyer_group"])

        completed = self.run_validator(ledger)

        self.assertEqual(completed.returncode, 1)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["summary"]["canonical_events"], 203)
        self.assertIn(
            "event.canonical_duplicate",
            {error["code"] for error in payload["errors"]},
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
