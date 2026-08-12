#!/usr/bin/env python3
"""Validate a normalized Stage 2 evidence ledger through a stable CLI seam."""

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit


SENSITIVE_IDENTITY_FIELDS = {"owner_id", "owner_id_new", "owner_info"}
WORKFLOW_IDS = {
    "WF01_ASSOC_MEMBERSHIP_ADMIN",
    "WF02_NONCLINICAL_LAB_SAMPLE_ADMIN",
    "WF03_AGRI_INPUT_FIELD_RENEWAL_ADMIN",
    "WF04_AUTO_SERVICE_PARTS_ADMIN",
    "WF05_PET_BOARDING_GROOMING_VAX_ADMIN",
    "WF06_CHILDCARE_ATTENDANCE_SUBSIDY_BILLING",
}
SOURCE_CATEGORIES = {"paid_task", "hiring", "corroboration"}
BUYER_KEY_RE = re.compile(r"^[a-z][a-z0-9]*_[0-9a-f]{16,64}$")
INITIAL_RUN_ID = "m3r5-initial-20260811"
SWEEP_IDS = (
    "m3r5-sweep-01-role-system-synonyms",
    "m3r5-sweep-02-artifact-exception-synonyms",
)
RUN_IDS = {INITIAL_RUN_ID, *SWEEP_IDS}
SOURCE_MATRIX = {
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
}
BLOCKER_CODES = {
    "dns_resolution_failed",
    "proxy_unavailable",
    "request_timeout",
    "http_error",
    "login_required",
    "anti_bot_challenge",
    "captcha_requires_intervention",
    "robots_or_terms_restriction",
    "source_schema_changed",
    "detail_url_invalid",
    "buyer_identity_unavailable",
    "publication_date_unavailable",
    "vertical_source_unavailable",
    "source_empty_after_valid_scan",
    "domain_specific_skill_id_not_verified",
    "outside_p90d",
    "scope_mismatch",
    "duplicate_only",
}
STOP_REASON_CODES = {
    "single_normalized_event",
    "fewer_than_two_direct_paid_buyers",
    "near_gate_search_exhausted",
    "identity_unavailable",
    "outside_scope",
    "duplicate_only",
    "budget_gate_failed",
    "no_payment_evidence",
    "publication_date_unavailable",
    "outside_p90d",
    "seller_supply_artifact",
    "current_product_or_process_artifact",
}
NON_EVENT_REASONS = {
    "publication_date_unavailable",
    "outside_p90d",
    "seller_supply_artifact",
    "current_product_or_process_artifact",
}
LISTING_UNAVAILABLE_CODES = {
    "listing_budget_unavailable",
    "budget_range_unavailable",
    "currency_unavailable",
    "not_publicly_available",
}
PAYMENT_UNAVAILABLE_CODES = {
    "payment_evidence_unavailable",
    "buyer_identity_unavailable",
    "award_status_unavailable",
    "historical_spend_unavailable",
    "not_publicly_available",
}
PAYMENT_KINDS = {"award", "hire", "historical_spend", "repeat_purchase"}
DIRECT_BUYER_PLATFORMS = {"freelancer", "guru", "peopleperhour", "upwork"}
COMBINED_BUDGET_PAYMENT_FIELDS = {
    "budget_or_payment",
    "budget_or_spend",
    "budget_and_spend",
    "budget_payment_evidence",
}


def sensitive_identity_paths(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if str(key).lower() in SENSITIVE_IDENTITY_FIELDS:
                yield child_path
            yield from sensitive_identity_paths(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from sensitive_identity_paths(child, f"{path}[{index}]")


def canonical_source_url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return None
        host = parsed.hostname.lower()
        if parsed.port:
            host = f"{host}:{parsed.port}"
        path = parsed.path.rstrip("/") or "/"
        hostname = parsed.hostname.lower()
        if (
            (hostname == "indeed.com" or hostname.endswith(".indeed.com"))
            and path in {"/viewjob", "/m/viewjob"}
        ):
            job_keys = parse_qs(parsed.query).get("jk", [])
            if (
                len(job_keys) == 1
                and re.fullmatch(r"[A-Za-z0-9_-]{4,128}", job_keys[0])
            ):
                return (
                    "https://www.indeed.com/viewjob?"
                    + urlencode({"jk": job_keys[0]})
                )
        if (
            hostname == "talk.newagtalk.com"
            and path.casefold() == "/forums/thread-view.asp"
        ):
            thread_ids = parse_qs(parsed.query).get("tid", [])
            if (
                len(thread_ids) == 1
                and re.fullmatch(r"[1-9][0-9]{0,19}", thread_ids[0])
            ):
                return (
                    "https://talk.newagtalk.com/forums/thread-view.asp?"
                    + urlencode({"tid": thread_ids[0]})
                )
            return None
        return f"{parsed.scheme.lower()}://{host}{path}"
    except ValueError:
        return None


def parse_timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def parse_timestamp_calendar_date(value):
    """Return the calendar date in the timestamp's explicitly supplied offset."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.date()


def job_signature(value):
    if not isinstance(value, dict):
        return None
    parts = []
    for field in ("trigger", "input", "verifiable_output"):
        item = value.get(field)
        if not isinstance(item, str) or not item.strip():
            return None
        parts.append(" ".join(item.split()).casefold())
    return tuple(parts)


def valid_listing_budget(record):
    if not isinstance(record, dict):
        return False
    if canonical_source_url(record.get("evidence_url")) is None:
        return False
    if record.get("status") == "available":
        value = record.get("value")
        return (
            isinstance(value, str)
            and bool(value.strip())
            and record.get("code") is None
        )
    if record.get("status") == "unavailable":
        return (
            record.get("code") in LISTING_UNAVAILABLE_CODES
            and record.get("value") is None
        )
    return False


def valid_payment_evidence(record):
    if not isinstance(record, dict):
        return False
    if canonical_source_url(record.get("evidence_url")) is None:
        return False
    if record.get("status") == "available":
        value = record.get("value")
        return (
            record.get("kind") in PAYMENT_KINDS
            and isinstance(value, str)
            and bool(value.strip())
            and record.get("code") is None
        )
    if record.get("status") == "unavailable":
        return (
            record.get("code") in PAYMENT_UNAVAILABLE_CODES
            and record.get("kind") is None
            and record.get("value") is None
        )
    return False


def main():
    if len(sys.argv) != 2:
        print(json.dumps({
            "ok": False,
            "schema_version": 1,
            "errors": [{
                "code": "input.usage.invalid",
                "path": "$",
                "message": "usage: validate_evidence.py <ledger.json>",
            }],
        }, sort_keys=True))
        return 2
    try:
        with open(sys.argv[1], encoding="utf-8") as handle:
            ledger = json.load(handle)
    except json.JSONDecodeError:
        print(json.dumps({
            "ok": False,
            "schema_version": 1,
            "errors": [{
                "code": "input.json.invalid",
                "path": "$",
                "message": "ledger input must contain valid JSON",
            }],
        }, sort_keys=True))
        return 2
    except OSError:
        print(json.dumps({
            "ok": False,
            "schema_version": 1,
            "errors": [{
                "code": "input.file.unreadable",
                "path": "$",
                "message": "ledger input could not be read",
            }],
        }, sort_keys=True))
        return 2
    if not isinstance(ledger, dict):
        print(json.dumps({
            "ok": False,
            "schema_version": 1,
            "errors": [{
                "code": "input.root.invalid",
                "path": "$",
                "message": "ledger JSON root must be an object",
            }],
        }, sort_keys=True))
        return 2

    errors = []
    if ledger.get("schema_version") != 1:
        errors.append({
            "code": "ledger.schema_version.invalid",
            "path": "$.schema_version",
            "message": "schema_version must equal 1",
        })
    if ledger.get("outcome") != "scoped_saturation":
        errors.append({
            "code": "ledger.outcome.invalid",
            "path": "$.outcome",
            "message": "this validator accepts only scoped_saturation ledgers",
        })
    for path in sensitive_identity_paths(ledger):
        errors.append({
            "code": "ledger.sensitive_identity.present",
            "path": path,
            "message": "raw buyer identity fields must never be persisted",
        })
    as_of = None
    try:
        as_of = date.fromisoformat(ledger.get("as_of", ""))
    except (TypeError, ValueError):
        errors.append({
            "code": "ledger.as_of.invalid",
            "path": "$.as_of",
            "message": "as_of must be an ISO calendar date",
        })
    if ledger.get("lookback_days") != 90:
        errors.append({
            "code": "ledger.lookback_days.invalid",
            "path": "$.lookback_days",
            "message": "lookback_days must equal the frozen 90-day window",
        })
    initial_matrix_completed_value = ledger.get("initial_matrix_completed_at")
    initial_matrix_completed_at = parse_timestamp(initial_matrix_completed_value)
    initial_matrix_completed_on = parse_timestamp_calendar_date(
        initial_matrix_completed_value
    )
    if initial_matrix_completed_at is None:
        errors.append({
            "code": "ledger.initial_matrix_completed_at.invalid",
            "path": "$.initial_matrix_completed_at",
            "message": "initial_matrix_completed_at must be a timezone-aware ISO timestamp",
        })
    targeted_searches = (
        ledger.get("targeted_searches")
        if isinstance(ledger.get("targeted_searches"), list)
        else []
    )
    auditable_targeted_searches = []
    for index, search in enumerate(targeted_searches):
        path = f"$.targeted_searches[{index}]"
        signature = job_signature(
            search.get("canonical_job") if isinstance(search, dict) else None
        )
        keys = (
            search.get("direct_paid_buyer_keys")
            if isinstance(search, dict)
            else None
        )
        urls = search.get("evidence_urls") if isinstance(search, dict) else None
        stopping_reason = (
            search.get("stopping_reason") if isinstance(search, dict) else None
        )
        valid_keys = (
            isinstance(keys, list)
            and len(keys) >= 2
            and len(set(keys)) == len(keys)
            and all(
                isinstance(key, str) and BUYER_KEY_RE.fullmatch(key)
                for key in keys
            )
        )
        canonical_urls = (
            [canonical_source_url(url) for url in urls]
            if isinstance(urls, list)
            else []
        )
        valid_evidence = (
            isinstance(search, dict)
            and search.get("workflow_id") in WORKFLOW_IDS
            and signature is not None
            and search.get("status") == "completed"
            and parse_timestamp(search.get("completed_at")) is not None
            and valid_keys
            and bool(canonical_urls)
            and all(canonical_urls)
            and len(set(canonical_urls)) == len(canonical_urls)
            and isinstance(stopping_reason, str)
            and bool(stopping_reason.strip())
        )
        if not valid_evidence:
            errors.append({
                "code": "targeted_search.evidence.invalid",
                "path": path,
                "message": (
                    "completed targeted searches need a job, buyer keys, timestamp, "
                    "evidence URLs, and stopping reason"
                ),
            })
        else:
            auditable_targeted_searches.append({
                "workflow_id": search["workflow_id"],
                "signature": signature,
                "buyer_keys": set(keys),
            })

    workflows = (
        ledger.get("workflows")
        if isinstance(ledger.get("workflows"), list)
        else []
    )
    workflow_ids = [
        workflow.get("workflow_id")
        for workflow in workflows
        if isinstance(workflow, dict)
    ]
    valid_workflow_ids = (
        len(workflow_ids) == len(WORKFLOW_IDS)
        and all(isinstance(workflow_id, str) for workflow_id in workflow_ids)
        and set(workflow_ids) == WORKFLOW_IDS
    )
    if not valid_workflow_ids:
        errors.append({
            "code": "coverage.workflow_set.invalid",
            "path": "$.workflows",
            "message": "workflows must contain each frozen workflow exactly once",
        })
    seen_event_ids = set()
    seen_signal_ids = set()
    seen_source_urls = set()
    direct_buyer_keys_global = set()
    normalized_event_count = 0
    for index, workflow in enumerate(workflows):
        signals = workflow.get("raw_signals") if isinstance(workflow, dict) else None
        signal_count = len(signals) if isinstance(signals, list) else 0
        if not 30 <= signal_count <= 50:
            errors.append({
                "code": "coverage.raw_signal_count.out_of_range",
                "path": f"$.workflows[{index}].raw_signals",
                "message": "each workflow must contain 30 to 50 raw signals",
            })
        categories = {
            signal.get("source_category")
            for signal in signals or []
            if isinstance(signal, dict)
        }
        if not SOURCE_CATEGORIES <= categories:
            errors.append({
                "code": "coverage.source_categories.incomplete",
                "path": f"$.workflows[{index}].raw_signals",
                "message": "each workflow needs paid_task, hiring, and corroboration signals",
            })
        initial_signals = [
            signal
            for signal in signals or []
            if isinstance(signal, dict)
            and signal.get("run_id") == INITIAL_RUN_ID
        ]
        initial_categories = {
            signal.get("source_category") for signal in initial_signals
        }
        if (
            len(initial_signals) < 30
            or not SOURCE_CATEGORIES <= initial_categories
        ):
            errors.append({
                "code": "coverage.initial_signal_set.incomplete",
                "path": f"$.workflows[{index}].raw_signals",
                "message": (
                    "the initial run itself needs at least 30 signals and all "
                    "three source categories before any sweep"
                ),
            })
        source_coverage = (
            workflow.get("source_coverage") if isinstance(workflow, dict) else None
        )
        coverage_pairs = []
        if not isinstance(source_coverage, list):
            source_coverage = []
        for coverage_index, record in enumerate(source_coverage):
            record_path = (
                f"$.workflows[{index}].source_coverage[{coverage_index}]"
            )
            pair = (
                record.get("source_category"),
                record.get("platform"),
            ) if isinstance(record, dict) else (None, None)
            coverage_pairs.append(pair)
            try:
                coverage_date = date.fromisoformat(
                    record.get("observed_at", "")
                    if isinstance(record, dict)
                    else ""
                )
            except (TypeError, ValueError):
                coverage_date = None
            status = record.get("status") if isinstance(record, dict) else None
            count = record.get("result_count") if isinstance(record, dict) else None
            code = record.get("code") if isinstance(record, dict) else None
            valid_common = (
                pair in SOURCE_MATRIX
                and record.get("run_id") == INITIAL_RUN_ID
                and coverage_date is not None
                and as_of is not None
                and as_of - timedelta(days=90) <= coverage_date <= as_of
                and canonical_source_url(record.get("evidence_url")) is not None
                and isinstance(count, int)
                and not isinstance(count, bool)
                and count >= 0
            ) if isinstance(record, dict) else False
            valid_status = (
                status == "observed" and code is None
            ) or (
                status == "typed_blocked"
                and code in BLOCKER_CODES
                and count == 0
            )
            if not valid_common or not valid_status:
                errors.append({
                    "code": "coverage.initial_record.invalid",
                    "path": record_path,
                    "message": (
                        "initial coverage needs the frozen run id, source pair, "
                        "date, evidence URL, count, and valid status"
                    ),
                })
        if (
            len(coverage_pairs) != len(SOURCE_MATRIX)
            or len(set(coverage_pairs)) != len(SOURCE_MATRIX)
            or set(coverage_pairs) != SOURCE_MATRIX
        ):
            errors.append({
                "code": "coverage.initial_matrix.invalid",
                "path": f"$.workflows[{index}].source_coverage",
                "message": "initial source_coverage must contain each frozen source once",
            })
        workflow_events = workflow.get("events", []) if isinstance(workflow, dict) else []
        local_signal_ids = {
            signal.get("signal_id")
            for signal in signals or []
            if isinstance(signal, dict) and isinstance(signal.get("signal_id"), str)
        }
        local_event_ids = set()
        events_by_id = {}
        for event_index, event in enumerate(workflow_events):
            event_id = event.get("event_id") if isinstance(event, dict) else None
            event_id_path = f"$.workflows[{index}].events[{event_index}].event_id"
            if not isinstance(event_id, str) or not event_id.strip():
                errors.append({
                    "code": "event.id.invalid",
                    "path": event_id_path,
                    "message": "event_id must be a non-empty string",
                })
            elif event_id in seen_event_ids:
                errors.append({
                    "code": "event.id.duplicate",
                    "path": event_id_path,
                    "message": "event_id must be globally unique",
                })
            else:
                seen_event_ids.add(event_id)
                local_event_ids.add(event_id)
                events_by_id[event_id] = event
            job = event.get("canonical_job") if isinstance(event, dict) else None
            valid_job = isinstance(job, dict) and all(
                isinstance(job.get(field), str) and job[field].strip()
                for field in ("trigger", "input", "verifiable_output")
            )
            if not valid_job:
                errors.append({
                    "code": "event.canonical_job.invalid",
                    "path": (
                        f"$.workflows[{index}].events[{event_index}].canonical_job"
                    ),
                    "message": (
                        "canonical_job needs non-empty trigger, input, and "
                        "verifiable_output"
                    ),
                })
            event_path = f"$.workflows[{index}].events[{event_index}].event_date"
            try:
                event_date = date.fromisoformat(event.get("event_date", ""))
            except (AttributeError, TypeError, ValueError):
                errors.append({
                    "code": "event.date.invalid",
                    "path": event_path,
                    "message": "event_date must be an ISO calendar date",
                })
            else:
                if as_of is not None:
                    window_start = as_of - timedelta(days=90)
                    if event_date < window_start or event_date > as_of:
                        errors.append({
                            "code": "event.date.out_of_window",
                            "path": event_path,
                            "message": "event_date must fall inside the inclusive 90-day window",
                        })
            buyer_path = f"$.workflows[{index}].events[{event_index}].buyer_group"
            buyer_group = event.get("buyer_group") if isinstance(event, dict) else None
            status = buyer_group.get("status") if isinstance(buyer_group, dict) else None
            key = buyer_group.get("key") if isinstance(buyer_group, dict) else None
            if status == "available":
                if not isinstance(key, str) or not BUYER_KEY_RE.fullmatch(key):
                    errors.append({
                        "code": "buyer.key.invalid",
                        "path": f"{buyer_path}.key",
                        "message": "available buyers need a non-reversible pseudonymous key",
                    })
            elif status in {"buyer_identity_unavailable", "not_applicable"}:
                if key is not None:
                    errors.append({
                        "code": "buyer.key.invalid",
                        "path": f"{buyer_path}.key",
                        "message": "unavailable or inapplicable buyer keys must be null",
                    })
            else:
                errors.append({
                    "code": "buyer.status.invalid",
                    "path": f"{buyer_path}.status",
                    "message": (
                        "buyer status must be available, buyer_identity_unavailable, "
                        "or not_applicable"
                    ),
                })
        clusters = workflow.get("clusters") if isinstance(workflow, dict) else None
        if not isinstance(clusters, list):
            clusters = []
        cluster_ids = set()
        cluster_signatures = set()
        event_memberships = {}
        signal_memberships = {}
        for cluster_index, cluster in enumerate(clusters):
            cluster_path = f"$.workflows[{index}].clusters[{cluster_index}]"
            cluster_id = cluster.get("cluster_id") if isinstance(cluster, dict) else None
            event_ids = cluster.get("event_ids") if isinstance(cluster, dict) else None
            signal_ids = cluster.get("signal_ids") if isinstance(cluster, dict) else None
            if (
                not isinstance(cluster_id, str)
                or not cluster_id.strip()
                or cluster_id in cluster_ids
            ):
                errors.append({
                    "code": "cluster.event_membership.invalid",
                    "path": f"{cluster_path}.cluster_id",
                    "message": "cluster IDs must be non-empty and unique",
                })
            else:
                cluster_ids.add(cluster_id)
            valid_event_ids = (
                isinstance(event_ids, list)
                and all(isinstance(event_id, str) for event_id in event_ids)
                and len(set(event_ids)) == len(event_ids)
                and set(event_ids) <= local_event_ids
            )
            if not valid_event_ids:
                errors.append({
                    "code": "cluster.event_membership.invalid",
                    "path": f"{cluster_path}.event_ids",
                    "message": "cluster event_ids must be unique events in this workflow",
                })
            for event_id in event_ids if isinstance(event_ids, list) else []:
                event_memberships.setdefault(event_id, []).append(cluster_id)
            valid_signal_ids = (
                isinstance(signal_ids, list)
                and bool(signal_ids)
                and all(isinstance(signal_id, str) for signal_id in signal_ids)
                and len(set(signal_ids)) == len(signal_ids)
                and set(signal_ids) <= local_signal_ids
            )
            if not valid_signal_ids:
                errors.append({
                    "code": "cluster.signal_membership.invalid",
                    "path": f"{cluster_path}.signal_ids",
                    "message": "cluster signal_ids must be unique signals in this workflow",
                })
            for signal_id in signal_ids if isinstance(signal_ids, list) else []:
                signal_memberships.setdefault(signal_id, []).append(cluster_id)

            signature = job_signature(
                cluster.get("canonical_job") if isinstance(cluster, dict) else None
            )
            if signature is not None:
                if signature in cluster_signatures:
                    errors.append({
                        "code": "cluster.canonical_duplicate",
                        "path": f"{cluster_path}.canonical_job",
                        "message": "one canonical job cannot be split across clusters",
                    })
                else:
                    cluster_signatures.add(signature)
            jobs_match = signature is not None and all(
                job_signature(events_by_id[event_id].get("canonical_job")) == signature
                for event_id in event_ids or []
                if event_id in events_by_id
            )
            reason = cluster.get("stop_reason") if isinstance(cluster, dict) else None
            evidence_urls = (
                cluster.get("stop_evidence_urls")
                if isinstance(cluster, dict)
                else None
            )
            valid_decision = (
                isinstance(cluster, dict)
                and cluster.get("status") == "stopped"
                and jobs_match
                and isinstance(reason, dict)
                and reason.get("code") in STOP_REASON_CODES
                and isinstance(reason.get("detail"), str)
                and bool(reason["detail"].strip())
                and isinstance(evidence_urls, list)
                and bool(evidence_urls)
                and all(canonical_source_url(url) for url in evidence_urls)
                and len(set(evidence_urls)) == len(evidence_urls)
            )
            if not valid_decision:
                errors.append({
                    "code": "cluster.decision.invalid",
                    "path": cluster_path,
                    "message": (
                        "saturation clusters must be stopped with one canonical job, "
                        "typed reason, detail, and evidence URLs"
                    ),
                })
        for event_index, event in enumerate(workflow_events):
            if not isinstance(event, dict):
                continue
            event_id = event.get("event_id")
            cluster_id = event.get("cluster_id")
            memberships = event_memberships.get(event_id, [])
            if (
                not isinstance(cluster_id, str)
                or len(memberships) != 1
                or memberships[0] != cluster_id
            ):
                errors.append({
                    "code": "cluster.event_membership.invalid",
                    "path": f"$.workflows[{index}].events[{event_index}].cluster_id",
                    "message": "every event must belong to exactly its declared cluster",
                })
        for signal_index, signal in enumerate(signals or []):
            if not isinstance(signal, dict):
                continue
            signal_id = signal.get("signal_id")
            cluster_id = signal.get("cluster_id")
            memberships = signal_memberships.get(signal_id, [])
            if (
                not isinstance(cluster_id, str)
                or len(memberships) != 1
                or memberships[0] != cluster_id
            ):
                errors.append({
                    "code": "cluster.signal_membership.invalid",
                    "path": f"$.workflows[{index}].raw_signals[{signal_index}].cluster_id",
                    "message": "every raw signal must belong to exactly its cluster",
                })
        referenced_event_ids = set()
        for signal_index, signal in enumerate(signals or []):
            base_path = f"$.workflows[{index}].raw_signals[{signal_index}]"
            source_category = (
                signal.get("source_category") if isinstance(signal, dict) else None
            )
            platform = signal.get("platform") if isinstance(signal, dict) else None
            if (
                (source_category, platform) not in SOURCE_MATRIX
                or not isinstance(platform, str)
                or not platform.strip()
            ):
                errors.append({
                    "code": "signal.source.invalid",
                    "path": base_path,
                    "message": "signals need an allowed source_category and non-empty platform",
                })
            if (
                not isinstance(signal, dict)
                or signal.get("run_id") not in RUN_IDS
            ):
                errors.append({
                    "code": "signal.run_id.invalid",
                    "path": f"{base_path}.run_id",
                    "message": "raw signals must belong to a frozen initial or sweep run",
                })
            observed_path = f"{base_path}.observed_at"
            try:
                observed_at = date.fromisoformat(
                    signal.get("observed_at", "") if isinstance(signal, dict) else ""
                )
            except (TypeError, ValueError):
                errors.append({
                    "code": "signal.observed_at.invalid",
                    "path": observed_path,
                    "message": "observed_at must be an ISO calendar date",
                })
            else:
                if as_of is not None and not (
                    as_of - timedelta(days=90) <= observed_at <= as_of
                ):
                    errors.append({
                        "code": "signal.observed_at.out_of_window",
                        "path": observed_path,
                        "message": "observed_at must fall inside the inclusive 90-day window",
                    })
                if (
                    isinstance(signal, dict)
                    and signal.get("run_id") == INITIAL_RUN_ID
                    and initial_matrix_completed_on is not None
                    and observed_at > initial_matrix_completed_on
                ):
                    errors.append({
                        "code": "signal.initial_time.invalid",
                        "path": observed_path,
                        "message": (
                            "initial-run signals cannot be observed after the "
                            "initial matrix completion"
                        ),
                    })
            signal_id = signal.get("signal_id") if isinstance(signal, dict) else None
            if not isinstance(signal_id, str) or not signal_id.strip():
                errors.append({
                    "code": "signal.id.invalid",
                    "path": f"{base_path}.signal_id",
                    "message": "signal_id must be a non-empty string",
                })
            elif signal_id in seen_signal_ids:
                errors.append({
                    "code": "signal.id.duplicate",
                    "path": f"{base_path}.signal_id",
                    "message": "signal_id must be globally unique",
                })
            else:
                seen_signal_ids.add(signal_id)

            source_url = canonical_source_url(
                signal.get("source_url") if isinstance(signal, dict) else None
            )
            if source_url is None:
                errors.append({
                    "code": "signal.source_url.invalid",
                    "path": f"{base_path}.source_url",
                    "message": "source_url must be an absolute HTTP(S) evidence URL",
                })
            elif source_url in seen_source_urls:
                errors.append({
                    "code": "signal.source_url.duplicate",
                    "path": f"{base_path}.source_url",
                    "message": "canonicalized source URLs must be globally unique",
                })
            else:
                seen_source_urls.add(source_url)

            event_id = signal.get("event_id") if isinstance(signal, dict) else None
            non_event_reason = (
                signal.get("non_event_reason") if isinstance(signal, dict) else None
            )
            if platform == "fiverr" and (
                event_id is not None
                or non_event_reason != "seller_supply_artifact"
            ):
                errors.append({
                    "code": "signal.fiverr_role.invalid",
                    "path": base_path,
                    "message": (
                        "Fiverr observations must remain non-event "
                        "seller-supply artifacts"
                    ),
                })
            if event_id is None:
                if non_event_reason not in NON_EVENT_REASONS:
                    errors.append({
                        "code": "signal.event_semantics.invalid",
                        "path": f"{base_path}.non_event_reason",
                        "message": "signals without events need a typed non_event_reason",
                    })
            elif non_event_reason is not None:
                errors.append({
                    "code": "signal.event_semantics.invalid",
                    "path": base_path,
                    "message": "non-event evidence cannot reference a canonical event",
                })
            elif event_id not in local_event_ids:
                errors.append({
                    "code": "signal.event_reference.invalid",
                    "path": f"{base_path}.event_id",
                    "message": "raw signals must reference an event in the same workflow",
                })
            elif events_by_id[event_id].get("cluster_id") != signal.get("cluster_id"):
                errors.append({
                    "code": "cluster.signal_event_mismatch",
                    "path": base_path,
                    "message": "event-bearing signals must share their event's cluster",
                })
            else:
                referenced_event_ids.add(event_id)
        for event_id in sorted(local_event_ids - referenced_event_ids):
            errors.append({
                "code": "event.unreferenced",
                "path": f"$.workflows[{index}].events",
                "message": f"event {event_id!r} has no raw-signal evidence",
            })
        paid_event_ids = {
            signal.get("event_id")
            for signal in signals or []
            if isinstance(signal, dict)
            and signal.get("source_category") == "paid_task"
            and signal.get("non_event_reason") is None
            and signal.get("event_id") in local_event_ids
        }
        direct_paid_event_ids = {
            signal.get("event_id")
            for signal in signals or []
            if isinstance(signal, dict)
            and signal.get("source_category") == "paid_task"
            and signal.get("platform") in DIRECT_BUYER_PLATFORMS
            and signal.get("non_event_reason") is None
            and signal.get("event_id") in local_event_ids
        }
        for event_index, event in enumerate(workflow_events):
            if (
                not isinstance(event, dict)
                or event.get("event_id") not in paid_event_ids
            ):
                continue
            event_path = f"$.workflows[{index}].events[{event_index}]"
            if any(field in event for field in COMBINED_BUDGET_PAYMENT_FIELDS):
                errors.append({
                    "code": "event.budget_payment.combined",
                    "path": event_path,
                    "message": "listing budget and payment evidence cannot share a field",
                })
            if not valid_listing_budget(event.get("listing_budget")):
                errors.append({
                    "code": "event.listing_budget.invalid",
                    "path": f"{event_path}.listing_budget",
                    "message": "paid events need typed listing-budget evidence",
                })
            if not valid_payment_evidence(event.get("payment_evidence")):
                errors.append({
                    "code": "event.payment_evidence.invalid",
                    "path": f"{event_path}.payment_evidence",
                    "message": "paid events need separate typed payment evidence",
                })
        seen_paid_event_signatures = set()
        duplicate_event_ids = set()
        for event_index, event in enumerate(workflow_events):
            if (
                not isinstance(event, dict)
                or event.get("event_id") not in direct_paid_event_ids
            ):
                continue
            group = event.get("buyer_group")
            key = group.get("key") if isinstance(group, dict) else None
            signature = job_signature(event.get("canonical_job"))
            if (
                not isinstance(group, dict)
                or group.get("status") != "available"
                or not isinstance(key, str)
                or not BUYER_KEY_RE.fullmatch(key)
                or signature is None
            ):
                continue
            canonical_signature = (signature, event.get("event_date"), key)
            if canonical_signature in seen_paid_event_signatures:
                duplicate_event_ids.add(event.get("event_id"))
                errors.append({
                    "code": "event.canonical_duplicate",
                    "path": f"$.workflows[{index}].events[{event_index}]",
                    "message": "same buyer, job, and day must normalize to one canonical event",
                })
            else:
                seen_paid_event_signatures.add(canonical_signature)
        normalized_workflow_event_count = (
            len(referenced_event_ids) - len(duplicate_event_ids)
        )
        normalized_event_count += normalized_workflow_event_count
        workflow_buyer_keys = set()
        for event_index, event in enumerate(workflow_events):
            if not isinstance(event, dict):
                continue
            event_id = event.get("event_id")
            group = event.get("buyer_group")
            status = group.get("status") if isinstance(group, dict) else None
            key = group.get("key") if isinstance(group, dict) else None
            if event_id in direct_paid_event_ids:
                if status not in {"available", "buyer_identity_unavailable"}:
                    errors.append({
                        "code": "buyer.status.invalid_for_source",
                        "path": f"$.workflows[{index}].events[{event_index}].buyer_group.status",
                        "message": (
                            "paid-task events need an available or explicitly "
                            "unavailable buyer"
                        ),
                    })
                elif (
                    status == "available"
                    and isinstance(key, str)
                    and BUYER_KEY_RE.fullmatch(key)
                ):
                    workflow_buyer_keys.add(key)
            elif status != "not_applicable":
                errors.append({
                    "code": "buyer.status.invalid_for_source",
                    "path": f"$.workflows[{index}].events[{event_index}].buyer_group.status",
                    "message": "non-paid evidence cannot contribute a direct buyer key",
                })
        direct_buyer_keys_global.update(workflow_buyer_keys)
        paid_clusters = {}
        for event in workflow_events:
            if (
                not isinstance(event, dict)
                or event.get("event_id") not in direct_paid_event_ids
                or event.get("event_id") in duplicate_event_ids
            ):
                continue
            group = event.get("buyer_group")
            key = group.get("key") if isinstance(group, dict) else None
            signature = job_signature(event.get("canonical_job"))
            if (
                isinstance(group, dict)
                and group.get("status") == "available"
                and isinstance(key, str)
                and BUYER_KEY_RE.fullmatch(key)
                and signature is not None
            ):
                paid_clusters.setdefault(signature, set()).add(key)
        workflow_id = workflow.get("workflow_id") if isinstance(workflow, dict) else None
        for signature, cluster_buyers in paid_clusters.items():
            if len(cluster_buyers) < 2:
                continue
            matching_search = any(
                search["workflow_id"] == workflow_id
                and search["signature"] == signature
                and cluster_buyers <= search["buyer_keys"]
                for search in auditable_targeted_searches
            )
            if not matching_search:
                errors.append({
                    "code": "cluster.targeted_search.missing",
                    "path": f"$.workflows[{index}].events",
                    "message": (
                        "clusters with two direct paid buyers need a completed "
                        "targeted search"
                    ),
                })
        computed_counts = {
            "raw_signals": signal_count,
            "canonical_events": normalized_workflow_event_count,
            "distinct_buyers": len(workflow_buyer_keys),
        }
        declared_counts = workflow.get("counts", {}) if isinstance(workflow, dict) else {}
        for field, computed in computed_counts.items():
            if declared_counts.get(field) != computed:
                errors.append({
                    "code": "counts.mismatch",
                    "path": f"$.workflows[{index}].counts.{field}",
                    "message": f"declared {field} must equal computed value {computed}",
                })
    raw_signals = [
        signal
        for workflow in workflows
        if isinstance(workflow, dict)
        for signal in workflow.get("raw_signals", [])
        if isinstance(signal, dict)
    ]
    signal_lookup = {}
    for workflow in workflows:
        if not isinstance(workflow, dict):
            continue
        workflow_id = workflow.get("workflow_id")
        for signal in workflow.get("raw_signals", []):
            if not isinstance(signal, dict):
                continue
            signal_id = signal.get("signal_id")
            if isinstance(signal_id, str) and signal_id not in signal_lookup:
                signal_lookup[signal_id] = {
                    "workflow_id": workflow_id,
                    "run_id": signal.get("run_id"),
                    "source_category": signal.get("source_category"),
                    "platform": signal.get("platform"),
                    "observed_at": signal.get("observed_at"),
                }
    summary = {
        "canonical_events": normalized_event_count,
        "distinct_buyers": len(direct_buyer_keys_global),
        "raw_signals": len(raw_signals),
        "workflows": len(workflows),
    }
    declared_counts = (
        ledger.get("counts", {})
        if isinstance(ledger.get("counts"), dict)
        else {}
    )
    for field in ("raw_signals", "canonical_events", "distinct_buyers"):
        if declared_counts.get(field) != summary[field]:
            errors.append({
                "code": "counts.mismatch",
                "path": f"$.counts.{field}",
                "message": f"declared {field} must equal computed value {summary[field]}",
            })
    sweeps = ledger.get("sweeps") if isinstance(ledger.get("sweeps"), list) else []
    sweep_sequences = [
        sweep.get("sequence") for sweep in sweeps if isinstance(sweep, dict)
    ]
    if len(sweeps) != 2 or sweep_sequences != [1, 2]:
        errors.append({
            "code": "sweep.count_or_sequence.invalid",
            "path": "$.sweeps",
            "message": "exactly two frozen sweeps with sequence 1 then 2 are required",
        })
    previous_completed = initial_matrix_completed_at
    for index, sweep in enumerate(sweeps):
        path = f"$.sweeps[{index}]"
        started = parse_timestamp(
            sweep.get("started_at") if isinstance(sweep, dict) else None
        )
        completed = parse_timestamp(
            sweep.get("completed_at") if isinstance(sweep, dict) else None
        )
        if (
            not isinstance(sweep, dict)
            or index >= len(SWEEP_IDS)
            or sweep.get("sweep_id") != SWEEP_IDS[index]
        ):
            errors.append({
                "code": "sweep.id.invalid",
                "path": f"{path}.sweep_id",
                "message": "sweep_id must match the frozen run-plan identifier",
            })
        sweep_workflows = sweep.get("workflow_ids", []) if isinstance(sweep, dict) else []
        if len(sweep_workflows) != len(WORKFLOW_IDS) or set(sweep_workflows) != WORKFLOW_IDS:
            errors.append({
                "code": "sweep.workflow_set.invalid",
                "path": f"{path}.workflow_ids",
                "message": "each sweep must cover every frozen workflow exactly once",
            })
        coverage_records = (
            sweep.get("coverage_records") if isinstance(sweep, dict) else None
        )
        if not isinstance(coverage_records, list):
            coverage_records = []
        coverage_keys = [
            (
                record.get("workflow_id"),
                record.get("source_category"),
                record.get("platform"),
            )
            if isinstance(record, dict)
            else (None, None, None)
            for record in coverage_records
        ]
        expected_coverage_keys = {
            (workflow_id, source_category, platform)
            for workflow_id in WORKFLOW_IDS
            for source_category, platform in SOURCE_MATRIX
        }
        if (
            len(coverage_keys) != len(expected_coverage_keys)
            or len(set(coverage_keys)) != len(expected_coverage_keys)
            or set(coverage_keys) != expected_coverage_keys
        ):
            errors.append({
                "code": "sweep.coverage_matrix.invalid",
                "path": f"{path}.coverage_records",
                "message": "each sweep needs one record for every workflow and source",
            })
        sweep_signal_ids = set()
        for record_index, record in enumerate(coverage_records):
            record_path = f"{path}.coverage_records[{record_index}]"
            status = record.get("status") if isinstance(record, dict) else None
            count = record.get("result_count") if isinstance(record, dict) else None
            code = record.get("code") if isinstance(record, dict) else None
            signal_ids = (
                record.get("new_signal_ids") if isinstance(record, dict) else None
            )
            try:
                coverage_date = date.fromisoformat(
                    record.get("observed_at", "")
                    if isinstance(record, dict)
                    else ""
                )
            except (TypeError, ValueError):
                coverage_date = None
            valid_common = (
                isinstance(record, dict)
                and coverage_date is not None
                and as_of is not None
                and as_of - timedelta(days=90) <= coverage_date <= as_of
                and canonical_source_url(record.get("evidence_url")) is not None
                and isinstance(count, int)
                and not isinstance(count, bool)
                and count >= 0
                and isinstance(signal_ids, list)
                and all(isinstance(signal_id, str) for signal_id in signal_ids)
                and len(set(signal_ids)) == len(signal_ids)
            )
            valid_status = (
                status == "observed" and code is None
            ) or (
                status == "typed_blocked"
                and code in BLOCKER_CODES
                and count == 0
                and signal_ids == []
            )
            if not valid_common or not valid_status:
                errors.append({
                    "code": "sweep.coverage_record.invalid",
                    "path": record_path,
                    "message": (
                        "sweep coverage needs valid metadata, count, signal IDs, "
                        "and observed or typed_blocked status"
                    ),
                })
            if (
                coverage_date is not None
                and started is not None
                and completed is not None
                and not started.date() <= coverage_date <= completed.date()
            ):
                errors.append({
                    "code": "sweep.coverage_time.invalid",
                    "path": f"{record_path}.observed_at",
                    "message": "coverage observations must occur during their sweep",
                })
            if isinstance(count, int) and isinstance(signal_ids, list):
                if count != len(signal_ids):
                    errors.append({
                        "code": "sweep.result_count.mismatch",
                        "path": f"{record_path}.result_count",
                        "message": "result_count must equal the referenced new signals",
                    })
            for signal_id in signal_ids if isinstance(signal_ids, list) else []:
                referenced = signal_lookup.get(signal_id)
                expected = {
                    "workflow_id": record.get("workflow_id"),
                    "run_id": sweep.get("sweep_id"),
                    "source_category": record.get("source_category"),
                    "platform": record.get("platform"),
                } if isinstance(record, dict) else None
                reference_matches = (
                    isinstance(referenced, dict)
                    and isinstance(expected, dict)
                    and all(
                        referenced.get(field) == value
                        for field, value in expected.items()
                    )
                )
                if not reference_matches or signal_id in sweep_signal_ids:
                    errors.append({
                        "code": "sweep.signal_reference.invalid",
                        "path": f"{record_path}.new_signal_ids",
                        "message": (
                            "new_signal_ids must uniquely reference matching signals "
                            "from this sweep"
                        ),
                    })
                else:
                    sweep_signal_ids.add(signal_id)
                    try:
                        signal_observed = date.fromisoformat(
                            referenced.get("observed_at", "")
                        )
                    except (TypeError, ValueError):
                        signal_observed = None
                    if (
                        signal_observed is not None
                        and started is not None
                        and completed is not None
                        and not started.date() <= signal_observed <= completed.date()
                    ):
                        errors.append({
                            "code": "signal.sweep_time.invalid",
                            "path": f"{record_path}.new_signal_ids",
                            "message": "sweep signals must be observed during their sweep",
                        })
        expected_sweep_signal_ids = {
            signal_id
            for signal_id, signal in signal_lookup.items()
            if signal.get("run_id") == sweep.get("sweep_id")
        }
        if sweep_signal_ids != expected_sweep_signal_ids:
            errors.append({
                "code": "sweep.signal_coverage.incomplete",
                "path": f"{path}.coverage_records",
                "message": "every signal created by this sweep must be covered once",
            })
        if started is None or completed is None:
            errors.append({
                "code": "sweep.timestamp.invalid",
                "path": path,
                "message": "sweep start and completion must be timezone-aware ISO timestamps",
            })
        elif previous_completed is None or started <= previous_completed or completed < started:
            errors.append({
                "code": "sweep.order.invalid",
                "path": path,
                "message": "sweeps must run after initial coverage and strictly in sequence",
            })
        if completed is not None:
            previous_completed = completed
        new_clusters = (
            sweep.get("new_provisional_clusters", [])
            if isinstance(sweep, dict)
            else []
        )
        if not isinstance(new_clusters, list):
            errors.append({
                "code": "sweep.new_provisional_clusters.invalid",
                "path": f"{path}.new_provisional_clusters",
                "message": "new_provisional_clusters must be a list",
            })
            new_clusters = []
        for cluster_index, cluster in enumerate(new_clusters):
            cluster_path = f"{path}.new_provisional_clusters[{cluster_index}]"
            keys = (
                cluster.get("direct_paid_buyer_keys", [])
                if isinstance(cluster, dict)
                else []
            )
            if not isinstance(keys, list) or any(
                not isinstance(key, str) or not BUYER_KEY_RE.fullmatch(key)
                for key in keys
            ):
                errors.append({
                    "code": "sweep.buyer_keys.invalid",
                    "path": f"{cluster_path}.direct_paid_buyer_keys",
                    "message": "sweep cluster buyers must use pseudonymous keys",
                })
                continue
            if len(set(keys)) != len(keys):
                errors.append({
                    "code": "sweep.buyer_keys.duplicate",
                    "path": f"{cluster_path}.direct_paid_buyer_keys",
                    "message": "duplicate buyer keys cannot increase a sweep cluster",
                })
            if len(set(keys)) >= 3:
                errors.append({
                    "code": "sweep.new_provisional_cluster.present",
                    "path": cluster_path,
                    "message": "a new three-buyer cluster invalidates scoped saturation",
                })
    payload = {
        "ok": not errors,
        "schema_version": 1,
        "summary": summary,
        "errors": errors,
    }
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if not errors else 1


def cli():
    try:
        return main()
    except (AttributeError, KeyError, TypeError, ValueError):
        print(json.dumps({
            "ok": False,
            "schema_version": 1,
            "errors": [{
                "code": "ledger.structure.invalid",
                "path": "$",
                "message": "ledger fields do not match the version 1 structure",
            }],
        }, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
