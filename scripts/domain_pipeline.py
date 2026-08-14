#!/usr/bin/env python3
"""数千域名的可恢复重筛流水线。

采集、浏览器补证据和模型语义粗分类都以磁盘台账为真值。每个批次原子落盘，重复运行
``run`` 只继续缺失工作；``next`` 每次只暴露一个小批次，避免把全量站点塞进上下文。

典型流程：
  python3 domain_pipeline.py run INPUT --run-dir RUN --signal-type hosted_checkout_referral_traffic
  python3 domain_pipeline.py run INPUT --run-dir RUN --cdp-fallback
  python3 domain_pipeline.py next RUN --out /tmp/review-task.json
  # 模型按 task 写 review.json
  python3 domain_pipeline.py accept RUN review.json
  python3 domain_pipeline.py check RUN
  python3 domain_pipeline.py export RUN --out final.json
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from enrich_domains import fetch_domain, iter_browser_fallback, load_domains  # noqa: E402


SCHEMA_VERSION = 1
DEFAULT_CHUNK_SIZE = 50
DEFAULT_MAX_BROWSER_ATTEMPTS = 2
MAX_REVIEW_TASK_BYTES = 250_000
BROWSER_ATTEMPT_RE = re.compile(r"^domain-(\d{8})-attempt-(\d{3})\.json$")
ALLOWED_REVIEW_STATUS = {"classified", "manual_review"}
ALLOWED_CONFIDENCE = {"high", "medium", "low", "unknown"}
FORBIDDEN_REVIEW_FIELDS = {
    "score", "opportunity_score", "go_no_go", "go-no-go", "verdict",
    "recommendation", "decision", "priority",
}
REQUIRED_CLASSIFICATION_FIELDS = {
    "product", "buyer", "job", "input_output", "payment_semantics", "confidence",
}


class PipelineError(RuntimeError):
    """运行目录或输入不满足可审计不变量。"""


class PipelineIncomplete(PipelineError):
    """运行结构有效，但仍有明确的待处理项。"""


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def atomic_write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def atomic_write_json(path, value):
    atomic_write_text(path, _json_text(value))


def atomic_write_jsonl(path, rows):
    encoded = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    atomic_write_text(path, encoded)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"invalid JSON {path}: {exc}") from exc


def read_jsonl(path):
    rows = []
    try:
        for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"line {line_no} is not an object")
            rows.append(value)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise PipelineError(f"invalid JSONL {path}: {exc}") from exc
    return rows


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _paths(run_dir):
    root = Path(run_dir).expanduser().resolve()
    return {
        "root": root,
        "manifest": root / "manifest.json",
        "seeds": root / "seeds.jsonl",
        "batches": root / "batches",
        "http": root / "http",
        "browser": root / "browser",
        "browser_attempts": root / "browser_attempts",
        "browser_session_failures": root / "browser_session_failures",
        "review_tasks": root / "review_tasks",
        "reviews": root / "reviews",
        "browser_queue": root / "browser_queue.jsonl",
        "summary": root / "summary.json",
        "final": root / "final.json",
    }


def _batch_name(batch_id, suffix):
    return f"batch-{int(batch_id):06d}.{suffix}"


def _input_batch_path(paths, batch_id):
    return paths["batches"] / _batch_name(batch_id, "jsonl")


def _http_batch_path(paths, batch_id):
    return paths["http"] / _batch_name(batch_id, "json")


def _review_task_path(paths, batch_id):
    return paths["review_tasks"] / _batch_name(batch_id, "json")


def _review_path(paths, batch_id):
    return paths["reviews"] / _batch_name(batch_id, "json")


def initialize_or_resume(
    input_path, run_dir, chunk_size=None, signal_type=None, max_browser_attempts=None,
):
    source = Path(input_path).expanduser().resolve()
    if not source.is_file():
        raise PipelineError(f"input file not found: {source}")
    paths = _paths(run_dir)
    manifest_path = paths["manifest"]
    source_hash = sha256_file(source)

    if manifest_path.exists():
        manifest = read_json(manifest_path)
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise PipelineError("unsupported manifest schema")
        if manifest.get("source_sha256") != source_hash:
            raise PipelineError("input content changed; refuse to mix a new list into this run")
        if chunk_size is not None and int(manifest.get("chunk_size", 0)) != int(chunk_size):
            raise PipelineError("chunk_size differs from the immutable run manifest")
        if signal_type is not None and manifest.get("signal_type") != signal_type:
            raise PipelineError("signal_type differs from the immutable run manifest")
        if (
            max_browser_attempts is not None
            and int(manifest.get("max_browser_attempts", DEFAULT_MAX_BROWSER_ATTEMPTS))
            != int(max_browser_attempts)
        ):
            raise PipelineError("max_browser_attempts differs from the immutable run manifest")
        validate_seed_layout(paths, manifest)
        return manifest, False

    if paths["root"].exists() and any(paths["root"].iterdir()):
        raise PipelineError("run directory is non-empty but has no manifest; choose a new directory")

    chunk_size = DEFAULT_CHUNK_SIZE if chunk_size is None else int(chunk_size)
    if chunk_size < 1 or chunk_size > 200:
        raise PipelineError("chunk_size must be between 1 and 200")
    signal_type = signal_type or "domain_list"
    max_browser_attempts = (
        DEFAULT_MAX_BROWSER_ATTEMPTS
        if max_browser_attempts is None
        else int(max_browser_attempts)
    )
    if max_browser_attempts < 1 or max_browser_attempts > 20:
        raise PipelineError("max_browser_attempts must be between 1 and 20")
    seeds, ingest = load_domains(source)
    indexed = [{"index": index, **row} for index, row in enumerate(seeds, 1)]
    total_batches = (len(indexed) + chunk_size - 1) // chunk_size
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "created_at": utc_now(),
        "source_file": str(source),
        "source_sha256": source_hash,
        "signal_type": signal_type,
        "payment_completion": (
            "unknown" if signal_type == "hosted_checkout_referral_traffic" else None
        ),
        "merchant_revenue": (
            "unknown" if signal_type == "hosted_checkout_referral_traffic" else None
        ),
        "chunk_size": chunk_size,
        "max_browser_attempts": max_browser_attempts,
        "total_batches": total_batches,
        "ingest": ingest,
    }
    for key in (
        "root", "batches", "http", "browser", "browser_attempts",
        "browser_session_failures", "review_tasks", "reviews",
    ):
        paths[key].mkdir(parents=True, exist_ok=True)
    atomic_write_jsonl(paths["seeds"], indexed)
    for offset in range(0, len(indexed), chunk_size):
        batch_id = offset // chunk_size + 1
        batch_rows = []
        for row in indexed[offset:offset + chunk_size]:
            batch_rows.append({**row, "batch_id": batch_id})
        atomic_write_jsonl(_input_batch_path(paths, batch_id), batch_rows)
    atomic_write_json(manifest_path, manifest)
    return manifest, True


def load_run(run_dir):
    paths = _paths(run_dir)
    if not paths["manifest"].is_file():
        raise PipelineError(f"manifest not found: {paths['manifest']}")
    manifest = read_json(paths["manifest"])
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise PipelineError("unsupported manifest schema")
    validate_seed_layout(paths, manifest)
    return paths, manifest


def validate_seed_layout(paths, manifest):
    expected = int(manifest.get("ingest", {}).get("valid_unique", -1))
    seeds = read_jsonl(paths["seeds"])
    if len(seeds) != expected:
        raise PipelineError(f"seed count mismatch: expected {expected}, got {len(seeds)}")
    domains = [row.get("domain") for row in seeds]
    indexes = [row.get("index") for row in seeds]
    if len(set(domains)) != len(domains) or indexes != list(range(1, len(seeds) + 1)):
        raise PipelineError("seed domains/indexes are not unique and contiguous")
    total_batches = int(manifest.get("total_batches", -1))
    expected_files = {_batch_name(i, "jsonl") for i in range(1, total_batches + 1)}
    actual_files = {path.name for path in paths["batches"].glob("*.jsonl")}
    if actual_files != expected_files:
        raise PipelineError("input batch file set differs from manifest")
    flattened = []
    for batch_id in range(1, total_batches + 1):
        batch = read_jsonl(_input_batch_path(paths, batch_id))
        if any(row.get("batch_id") != batch_id for row in batch):
            raise PipelineError(f"batch id mismatch in input batch {batch_id}")
        flattened.extend(batch)
    if [row.get("domain") for row in flattened] != domains:
        raise PipelineError("input batches do not preserve the seed order")


def _validate_batch_records(expected, actual, label):
    if not isinstance(actual, list):
        raise PipelineError(f"{label} records must be a list")
    expected_pairs = [(row.get("index"), row.get("domain")) for row in expected]
    actual_pairs = [(row.get("index"), row.get("domain")) for row in actual]
    if actual_pairs != expected_pairs:
        raise PipelineError(f"{label} does not exactly match its input batch")


def load_http_records(paths, manifest):
    expected_names = {_batch_name(i, "json") for i in range(1, manifest["total_batches"] + 1)}
    extras = {p.name for p in paths["http"].glob("*.json")} - expected_names
    if extras:
        raise PipelineError(f"unexpected HTTP batch files: {sorted(extras)}")
    records = []
    completed = []
    for batch_id in range(1, manifest["total_batches"] + 1):
        output_path = _http_batch_path(paths, batch_id)
        if not output_path.exists():
            continue
        payload = read_json(output_path)
        expected = read_jsonl(_input_batch_path(paths, batch_id))
        if payload.get("schema_version") != SCHEMA_VERSION or payload.get("batch_id") != batch_id:
            raise PipelineError(f"invalid HTTP batch envelope: {output_path}")
        actual = payload.get("records")
        _validate_batch_records(expected, actual, f"HTTP batch {batch_id}")
        records.extend(actual)
        completed.append(batch_id)
    return records, completed


def process_http(run_dir, workers=6, timeout=12, max_batches=0, fetcher=fetch_domain):
    paths, manifest = load_run(run_dir)
    _records, completed = load_http_records(paths, manifest)
    completed = set(completed)
    processed_now = 0
    for batch_id in range(1, manifest["total_batches"] + 1):
        if batch_id in completed:
            continue
        if max_batches > 0 and processed_now >= max_batches:
            break
        seeds = read_jsonl(_input_batch_path(paths, batch_id))
        results = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(fetcher, row, timeout) for row in seeds]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())
        order = {row["domain"]: row["index"] for row in seeds}
        results.sort(key=lambda row: order[row["domain"]])
        _validate_batch_records(seeds, results, f"new HTTP batch {batch_id}")
        atomic_write_json(_http_batch_path(paths, batch_id), {
            "schema_version": SCHEMA_VERSION,
            "batch_id": batch_id,
            "completed_at": utc_now(),
            "records": results,
        })
        processed_now += 1
        print(f"http batch {batch_id}/{manifest['total_batches']} saved", file=sys.stderr)
    return refresh_artifacts(run_dir)


def _load_browser_overlays(paths, http_by_index):
    overlays = {}
    for path in sorted(paths["browser"].glob("*.json")):
        value = read_json(path)
        index = value.get("index")
        domain = value.get("domain")
        original = http_by_index.get(index)
        if not original or original.get("domain") != domain:
            raise PipelineError(f"browser result has no matching HTTP record: {path}")
        if original.get("evidence_status") == "metadata_clear":
            raise PipelineError(f"browser result unexpectedly replaces clear metadata: {path}")
        if value.get("evidence_status") not in {"browser_confirmed", "manual_review"}:
            raise PipelineError(f"invalid browser evidence status: {path}")
        if value.get("browser_checked") is not True:
            raise PipelineError(f"browser result lacks completion marker: {path}")
        if index in overlays:
            raise PipelineError(f"duplicate browser result for index {index}")
        overlays[index] = value
    return overlays


def _load_browser_attempts(paths, http_by_index):
    attempts = {}
    for path in sorted(paths["browser_attempts"].glob("*.json")):
        match = BROWSER_ATTEMPT_RE.fullmatch(path.name)
        if not match:
            raise PipelineError(f"unexpected browser attempt file: {path}")
        file_index, attempt_no = (int(value) for value in match.groups())
        value = read_json(path)
        index = value.get("index")
        original = http_by_index.get(index)
        if file_index != index or not original or original.get("domain") != value.get("domain"):
            raise PipelineError(f"browser attempt has no matching HTTP record: {path}")
        if original.get("evidence_status") == "metadata_clear":
            raise PipelineError(f"browser attempt unexpectedly targets clear metadata: {path}")
        if value.get("evidence_status") != "manual_review" or not value.get("browser_error"):
            raise PipelineError(f"browser attempt must preserve an explicit browser error: {path}")
        if value.get("browser_checked") is not True:
            raise PipelineError(f"browser attempt lacks completion marker: {path}")
        used = {item[0] for item in attempts.get(index, [])}
        if attempt_no in used:
            raise PipelineError(f"duplicate browser attempt number: {path}")
        attempts.setdefault(index, []).append((attempt_no, path, value))
    for values in attempts.values():
        values.sort(key=lambda item: item[0])
        if [item[0] for item in values] != list(range(1, len(values) + 1)):
            raise PipelineError("browser attempt numbers must be contiguous from 1")
    return attempts


def _record_browser_session_failure(paths, exc):
    existing = sorted(paths["browser_session_failures"].glob("failure-*.json"))
    sequence = len(existing) + 1
    path = paths["browser_session_failures"] / f"failure-{sequence:06d}.json"
    atomic_write_json(path, {
        "schema_version": SCHEMA_VERSION,
        "failed_at": utc_now(),
        "error_type": type(exc).__name__,
        "error": str(exc)[:300],
        "queue_preserved": True,
    })
    return path


def _load_browser_session_failures(paths):
    failures = []
    for expected, path in enumerate(sorted(paths["browser_session_failures"].glob("*.json")), 1):
        if path.name != f"failure-{expected:06d}.json":
            raise PipelineError(f"unexpected browser session failure file: {path}")
        value = read_json(path)
        if value.get("schema_version") != SCHEMA_VERSION or value.get("queue_preserved") is not True:
            raise PipelineError(f"invalid browser session failure record: {path}")
        failures.append(value)
    return failures


def combined_evidence(run_dir):
    paths, manifest = load_run(run_dir)
    http_records, completed_batches = load_http_records(paths, manifest)
    http_by_index = {row["index"]: row for row in http_records}
    if len(http_by_index) != len(http_records):
        raise PipelineError("duplicate index in HTTP records")
    overlays = _load_browser_overlays(paths, http_by_index)
    combined = [overlays.get(row["index"], row) for row in http_records]
    combined.sort(key=lambda row: row["index"])
    return paths, manifest, combined, completed_batches, http_records, overlays


def process_browser(run_dir, limit=0, max_attempts=None, browser_processor=iter_browser_fallback):
    paths, manifest, _combined, _completed, http_records, overlays = combined_evidence(run_dir)
    manifest_attempts = int(manifest.get("max_browser_attempts", DEFAULT_MAX_BROWSER_ATTEMPTS))
    if max_attempts is not None and int(max_attempts) != manifest_attempts:
        raise PipelineError("max_browser_attempts differs from the immutable run manifest")
    max_attempts = manifest_attempts
    if max_attempts < 1 or max_attempts > 20:
        raise PipelineError("max_browser_attempts must be between 1 and 20")
    http_by_index = {row["index"]: row for row in http_records}
    attempts = _load_browser_attempts(paths, http_by_index)
    for index, values in attempts.items():
        if index not in overlays and len(values) >= max_attempts:
            latest = values[-1][2]
            out = paths["browser"] / f"domain-{index:08d}.json"
            atomic_write_json(out, latest)
            overlays[index] = latest
    pending = [
        row for row in http_records
        if row.get("evidence_status") != "metadata_clear" and row["index"] not in overlays
    ]
    if limit > 0:
        pending = pending[:limit]
    if not pending:
        return refresh_artifacts(run_dir)
    try:
        for record in browser_processor(pending):
            expected = next((row for row in pending if row["index"] == record.get("index")), None)
            if not expected or expected.get("domain") != record.get("domain"):
                raise PipelineError("browser processor returned an unexpected domain")
            if record.get("evidence_status") not in {"browser_confirmed", "manual_review"}:
                raise PipelineError("browser result must be browser_confirmed or manual_review")
            out = paths["browser"] / f"domain-{record['index']:08d}.json"
            if out.exists():
                raise PipelineError(f"refuse to overwrite browser result: {out}")
            if record.get("evidence_status") == "manual_review" and record.get("browser_error"):
                previous = attempts.get(record["index"], [])
                attempt_no = len(previous) + 1
                attempt_path = paths["browser_attempts"] / (
                    f"domain-{record['index']:08d}-attempt-{attempt_no:03d}.json"
                )
                atomic_write_json(attempt_path, record)
                attempts.setdefault(record["index"], []).append((attempt_no, attempt_path, record))
                if attempt_no >= max_attempts:
                    atomic_write_json(out, record)
            else:
                atomic_write_json(out, record)
    except PipelineError:
        raise
    except Exception as exc:
        failure_path = _record_browser_session_failure(paths, exc)
        raise PipelineIncomplete(
            f"browser session failed; queue preserved; recorded {failure_path.name}"
        ) from exc
    return refresh_artifacts(run_dir)


def _compact_evidence(record):
    source = record.get("source") or {}
    source_fields = source.get("source_fields", {})
    if not isinstance(source_fields, dict):
        source_fields = {}
    compact_source = {
        str(key)[:80]: str(value)[:120]
        for key, value in list(source_fields.items())[:8]
    }
    return {
        "index": record.get("index"),
        "domain": record.get("domain"),
        "title": str(record.get("title", ""))[:300],
        "description": str(record.get("description", ""))[:600],
        "h1": str(record.get("h1", ""))[:300],
        "ctas": [str(value)[:100] for value in (record.get("ctas") or [])[:6]],
        "pricing_url": str(record.get("pricing_url", ""))[:500],
        "final_url": str(record.get("final_url", ""))[:500],
        "evidence_status": record.get("evidence_status"),
        "source_fields": compact_source,
    }


def ensure_review_tasks(run_dir):
    paths, manifest, combined, completed, _http, _overlays = combined_evidence(run_dir)
    state = build_state(run_dir, _preloaded=(paths, manifest, combined, completed))
    if not state["evidence_complete"]:
        raise PipelineIncomplete("evidence collection is incomplete; finish HTTP/browser queues first")
    by_batch = {batch_id: [] for batch_id in range(1, manifest["total_batches"] + 1)}
    for record in combined:
        by_batch[record["batch_id"]].append(_compact_evidence(record))
    for batch_id, records in by_batch.items():
        task = {
            "schema_version": SCHEMA_VERSION,
            "batch_id": batch_id,
            "signal_type": manifest["signal_type"],
            "payment_completion": manifest["payment_completion"],
            "merchant_revenue": manifest["merchant_revenue"],
            "instructions": {
                "purpose": "事实粗分类，不做机会评分或 go/no-go",
                "required_fields": [
                    "domain", "product", "buyer", "job", "input_output",
                    "payment_semantics", "confidence", "review_status",
                ],
                "review_status": ["classified", "manual_review"],
                "unknown_rule": "证据不足时保留 manual_review，并填写 manual_review_reason",
            },
            "records": records,
        }
        task_bytes = len(_json_text(task).encode("utf-8"))
        if task_bytes > MAX_REVIEW_TASK_BYTES:
            raise PipelineError(
                f"review task {batch_id} is {task_bytes} bytes; start a new run with smaller chunk_size"
            )
        path = _review_task_path(paths, batch_id)
        if path.exists():
            existing = read_json(path)
            if existing != task:
                raise PipelineError(f"review task drift detected: {path}")
        else:
            atomic_write_json(path, task)
    return paths, manifest


def _validate_review_payload(task, payload):
    if payload.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        raise PipelineError("unsupported review schema")
    if payload.get("batch_id") != task.get("batch_id"):
        raise PipelineError("review batch_id does not match the task")
    records = payload.get("records")
    if not isinstance(records, list):
        raise PipelineError("review records must be a list")
    expected_domains = [row["domain"] for row in task["records"]]
    actual_domains = [row.get("domain") if isinstance(row, dict) else None for row in records]
    if actual_domains != expected_domains:
        raise PipelineError("review must contain every task domain exactly once and in order")
    for row in records:
        forbidden = FORBIDDEN_REVIEW_FIELDS.intersection(row)
        if forbidden:
            raise PipelineError(f"review crosses the fact-only boundary: {sorted(forbidden)}")
        status = row.get("review_status")
        if status not in ALLOWED_REVIEW_STATUS:
            raise PipelineError(f"invalid review_status for {row.get('domain')}")
        if status == "classified":
            missing = [key for key in REQUIRED_CLASSIFICATION_FIELDS if not str(row.get(key, "")).strip()]
            if missing:
                raise PipelineError(f"classified row {row.get('domain')} missing {sorted(missing)}")
            if row.get("confidence") not in ALLOWED_CONFIDENCE:
                raise PipelineError(f"invalid confidence for {row.get('domain')}")
        elif not str(row.get("manual_review_reason", "")).strip():
            raise PipelineError(f"manual_review row {row.get('domain')} needs a reason")
    return records


def accept_review(run_dir, review_file):
    paths, _manifest = ensure_review_tasks(run_dir)
    payload = read_json(review_file)
    batch_id = payload.get("batch_id")
    if not isinstance(batch_id, int) or batch_id < 1:
        raise PipelineError("review batch_id must be a positive integer")
    task_path = _review_task_path(paths, batch_id)
    if not task_path.exists():
        raise PipelineError(f"review task not found for batch {batch_id}")
    task = read_json(task_path)
    records = _validate_review_payload(task, payload)
    accepted = {
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch_id,
        "accepted_at": utc_now(),
        "records": records,
    }
    out = _review_path(paths, batch_id)
    if out.exists():
        existing = read_json(out)
        if existing.get("records") == records:
            return refresh_artifacts(run_dir)
        raise PipelineError(f"review batch {batch_id} already exists with different content")
    atomic_write_json(out, accepted)
    return refresh_artifacts(run_dir)


def load_reviews(paths, manifest):
    expected_names = {_batch_name(i, "json") for i in range(1, manifest["total_batches"] + 1)}
    extras = {p.name for p in paths["reviews"].glob("*.json")} - expected_names
    if extras:
        raise PipelineError(f"unexpected review files: {sorted(extras)}")
    records = []
    completed = []
    for batch_id in range(1, manifest["total_batches"] + 1):
        path = _review_path(paths, batch_id)
        if not path.exists():
            continue
        task_path = _review_task_path(paths, batch_id)
        if not task_path.exists():
            raise PipelineError(f"review exists without task: {path}")
        payload = read_json(path)
        task = read_json(task_path)
        records.extend(_validate_review_payload(task, payload))
        completed.append(batch_id)
    return records, completed


def build_state(run_dir, _preloaded=None):
    if _preloaded:
        paths, manifest, combined, completed_batches = _preloaded
        http_records, _ = load_http_records(paths, manifest)
        overlays = _load_browser_overlays(paths, {row["index"]: row for row in http_records})
    else:
        paths, manifest, combined, completed_batches, http_records, overlays = combined_evidence(run_dir)
    valid_unique = int(manifest["ingest"]["valid_unique"])
    http_complete = len(completed_batches) == manifest["total_batches"]
    browser_queue = [row for row in http_records if row.get("evidence_status") != "metadata_clear"]
    browser_attempts = _load_browser_attempts(paths, {row["index"]: row for row in http_records})
    browser_session_failures = _load_browser_session_failures(paths)
    browser_pending_rows = [row for row in browser_queue if row["index"] not in overlays]
    statuses = Counter(row.get("evidence_status") or "unknown" for row in combined)
    review_records, review_batches = load_reviews(paths, manifest)
    evidence_complete = http_complete and not browser_pending_rows
    coverage_ok = http_complete and len(combined) == valid_unique
    state = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": utc_now(),
        "input_rows": manifest["ingest"].get("input_rows", 0),
        "header_rows": manifest["ingest"].get("header_rows", 0),
        "invalid_rows": manifest["ingest"].get("invalid_rows", 0),
        "duplicate_rows": manifest["ingest"].get("duplicate_rows", 0),
        "valid_unique": valid_unique,
        "chunk_size": manifest["chunk_size"],
        "http_total_batches": manifest["total_batches"],
        "http_completed_batches": len(completed_batches),
        "http_records": len(http_records),
        "http_missing": valid_unique - len(http_records),
        "http_complete": http_complete,
        "browser_queue_total": len(browser_queue),
        "browser_completed": len(overlays),
        "browser_pending": len(browser_pending_rows),
        "browser_failed_attempts": sum(len(values) for values in browser_attempts.values()),
        "browser_session_failures": len(browser_session_failures),
        "evidence_statuses": dict(sorted(statuses.items())),
        "evidence_complete": evidence_complete,
        "review_total_batches": manifest["total_batches"],
        "review_completed_batches": len(review_batches),
        "review_records": len(review_records),
        "review_pending": valid_unique - len(review_records),
        "records_out": len(combined),
        "silent_drop": valid_unique - len(combined) if http_complete else None,
        "coverage_ok": coverage_ok,
    }
    state["workflow_complete"] = (
        state["evidence_complete"]
        and state["coverage_ok"]
        and state["review_pending"] == 0
        and state["silent_drop"] == 0
    )
    return state


def refresh_artifacts(run_dir):
    paths, _manifest, _combined, _completed, http_records, overlays = combined_evidence(run_dir)
    pending = [
        _compact_evidence(row) for row in http_records
        if row.get("evidence_status") != "metadata_clear" and row["index"] not in overlays
    ]
    atomic_write_jsonl(paths["browser_queue"], pending)
    state = build_state(run_dir)
    atomic_write_json(paths["summary"], state)
    return state


def next_review_task(run_dir, out=None):
    paths, manifest = ensure_review_tasks(run_dir)
    _records, completed = load_reviews(paths, manifest)
    completed = set(completed)
    pending = next((i for i in range(1, manifest["total_batches"] + 1) if i not in completed), None)
    if pending is None:
        return None
    task = read_json(_review_task_path(paths, pending))
    if out:
        atomic_write_json(Path(out).expanduser(), task)
    return task


def export_run(run_dir, out, allow_incomplete=False):
    paths, manifest, combined, _completed, _http, _overlays = combined_evidence(run_dir)
    state = build_state(run_dir)
    if not state["workflow_complete"] and not allow_incomplete:
        raise PipelineIncomplete("run is incomplete; inspect status or pass --allow-incomplete")
    review_records, _batches = load_reviews(paths, manifest)
    review_by_domain = {row["domain"]: row for row in review_records}
    merged = []
    for evidence in combined:
        row = dict(evidence)
        if evidence["domain"] in review_by_domain:
            row["review"] = review_by_domain[evidence["domain"]]
        merged.append(row)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "source_file": manifest["source_file"],
        "source_sha256": manifest["source_sha256"],
        "signal_type": manifest["signal_type"],
        "payment_completion": manifest["payment_completion"],
        "merchant_revenue": manifest["merchant_revenue"],
        "generated_at": utc_now(),
        "summary": state,
        "records": merged,
    }
    atomic_write_json(Path(out).expanduser(), payload)
    if state["workflow_complete"]:
        atomic_write_json(paths["final"], payload)
    return payload


def print_state(state):
    print(json.dumps(state, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description="数千域名的分块、断点续跑和守恒重筛流水线")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="初始化或继续 HTTP/浏览器证据采集")
    run.add_argument("input")
    run.add_argument("--run-dir", required=True)
    run.add_argument("--chunk-size", type=int, help="新运行的固定批次大小（默认 50）")
    run.add_argument("--signal-type", help="新运行的输入信号类型；续跑时从 manifest 读取")
    run.add_argument("--workers", type=int, default=6, help="单个 HTTP 批次并发数（默认 6）")
    run.add_argument("--timeout", type=int, default=12, help="单站 HTTP 超时秒数（默认 12）")
    run.add_argument(
        "--max-http-batches", type=int, default=0,
        help="本次最多跑多少个新 HTTP 批次（默认 0=全部；重跑自动续跑）",
    )
    run.add_argument("--cdp-fallback", action="store_true")
    run.add_argument(
        "--browser-limit", type=int, default=50,
        help="本次最多补采多少站（默认 50；重复 run 自动续跑，0=不设上限）",
    )
    run.add_argument(
        "--max-browser-attempts", type=int,
        help="新运行的单站浏览器异常最多尝试次数（默认 2；续跑从 manifest 读取）",
    )

    status = sub.add_parser("status", help="只读查看持久化进度")
    status.add_argument("run_dir")

    nxt = sub.add_parser("next", help="输出下一个未完成的紧凑模型粗分类批次")
    nxt.add_argument("run_dir")
    nxt.add_argument("--out")

    accept = sub.add_parser("accept", help="验证并原子接收一个模型粗分类结果")
    accept.add_argument("run_dir")
    accept.add_argument("review_file")

    check = sub.add_parser("check", help="校验全量流程是否真正完成")
    check.add_argument("run_dir")

    export = sub.add_parser("export", help="合并证据和粗分类台账")
    export.add_argument("run_dir")
    export.add_argument("--out", required=True)
    export.add_argument("--allow-incomplete", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "run":
            _manifest, created = initialize_or_resume(
                args.input, args.run_dir, args.chunk_size, args.signal_type,
                args.max_browser_attempts,
            )
            print("initialized" if created else "resuming", file=sys.stderr)
            state = process_http(
                args.run_dir, args.workers, args.timeout, args.max_http_batches,
            )
            if args.cdp_fallback and state["http_complete"]:
                state = process_browser(
                    args.run_dir,
                    args.browser_limit,
                    _manifest.get("max_browser_attempts", DEFAULT_MAX_BROWSER_ATTEMPTS),
                )
            elif args.cdp_fallback:
                print("HTTP batches incomplete; browser queue deferred", file=sys.stderr)
            if state["evidence_complete"]:
                ensure_review_tasks(args.run_dir)
                state = refresh_artifacts(args.run_dir)
            print_state(state)
            return 0
        if args.command == "status":
            print_state(build_state(args.run_dir))
            return 0
        if args.command == "next":
            task = next_review_task(args.run_dir, args.out)
            if task is None:
                print(json.dumps({"pending": False}, ensure_ascii=False))
            elif args.out:
                print(json.dumps({"pending": True, "batch_id": task["batch_id"], "out": args.out}, ensure_ascii=False))
            else:
                print(json.dumps(task, ensure_ascii=False, indent=2))
            return 0
        if args.command == "accept":
            print_state(accept_review(args.run_dir, args.review_file))
            return 0
        if args.command == "check":
            state = build_state(args.run_dir)
            print_state(state)
            return 0 if state["workflow_complete"] else 1
        if args.command == "export":
            payload = export_run(args.run_dir, args.out, args.allow_incomplete)
            print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
            return 0
    except PipelineIncomplete as exc:
        print(json.dumps({"error": "incomplete", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except PipelineError as exc:
        print(json.dumps({"error": "invalid", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
