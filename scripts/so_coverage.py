#!/usr/bin/env python3
"""Serial website Search Overview coverage over a host ledger.

Uses sw_search_overview.collect as the only collector. 额度 / login / captcha /
trial-ended close the calendar gate until the next Asia/Shanghai date. Other
typed stops (cdp_timeout, sidebar) checkpoint but can retry the same day when
CDP is healthy. They never become typed no_data and never imply a blocked goal.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
TERMINAL = frozenset({"exclude", "captured", "no_data"})
TYPED_STOPS = frozenset(
    {
        "quota_exhausted",
        "login_required",
        "requires_intervention",
        "trial_ended",
        "timeout_or_unrecognized",
        "cdp_timeout",
        "cross_host",
        "upstream_rate_limited",
        "sidebar_failed",
        "sidebar_href_stale_key",
        "exact_website_not_found",
        "unbound_or_wrong_report",
        "body_unbound",
        "selection_failed",
    }
)
QUOTA_WAIT_STOPS = frozenset(
    {
        "quota_exhausted",
        "trial_ended",
        "login_required",
        "requires_intervention",
    }
)


def shanghai_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(SHANGHAI)
    if now.tzinfo is None:
        return now.replace(tzinfo=SHANGHAI)
    return now.astimezone(SHANGHAI)


def shanghai_today(now: datetime | None = None) -> str:
    return shanghai_now(now).date().isoformat()


def next_shanghai_date(now: datetime | None = None) -> str:
    return (shanghai_now(now).date() + timedelta(days=1)).isoformat()


def resume_gate_open(
    resume_not_before: str | None,
    now: datetime | None = None,
    stop_kind: str | None = None,
) -> bool:
    if stop_kind and stop_kind not in QUOTA_WAIT_STOPS:
        return True
    if not resume_not_before:
        return True
    return shanghai_today(now) >= str(resume_not_before)


def goal_status_after_stop() -> str:
    return "active"


def collect_error_result(host: str, error: BaseException) -> dict:
    message = str(error)[:500]
    stop = "selection_failed"
    if isinstance(error, TimeoutError):
        stop = "cdp_timeout"
    elif "quota exhausted" in message.lower() or "今日配额" in message:
        stop = "quota_exhausted"
    elif "not on sim.3ue.co" in message:
        stop = "cross_host"
    return {
        "kind": "stop",
        "stop_kind": stop,
        "host": host,
        "error": message,
        "source_host": "sim.3ue.co",
    }


def sem_followup_payload(root: Path) -> dict:
    """When SIM stops, remaining send_sem words still consume today's SEM quota."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from sem_keywords import keep_for_sem_pending

    pending = keep_for_sem_pending(root)
    return {
        "sem_followup": "run_same_day" if pending else "none",
        "sem_pending_n": len(pending),
    }


def next_action_for_checkpoint(checkpoint: dict) -> str:
    host = checkpoint["next_host"]
    if checkpoint.get("stop_kind") in QUOTA_WAIT_STOPS:
        return (
            f"SIM wait until {checkpoint['resume_not_before']} Asia/Shanghai. "
            f"Same day: if keep-for-sem.txt has unqueried send_sem words, run sem_keywords.py now; "
            f"do not wait for SIM. Resume so_coverage.py on {host} after that date."
        )
    return f"Retry so_coverage.py on {host} without attaching a hung sim tab; keep status active"


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def load_checkpoint(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_checkpoint(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def next_pending_host(rows: list[dict], start_host: str | None = None) -> str | None:
    if start_host:
        for row in rows:
            if row.get("host") == start_host and row.get("status") == "pending":
                return start_host
    for row in rows:
        if row.get("status") == "pending":
            return row.get("host")
    return None


def build_checkpoint(
    host: str,
    stop_kind: str,
    now: datetime | None = None,
    extra: dict | None = None,
) -> dict:
    if stop_kind in {"captured", "no_data", None, ""}:
        raise ValueError(f"stop_kind must be a typed stop, not {stop_kind!r}")
    payload = {
        "next_host": host,
        "resume_not_before": next_shanghai_date(now),
        "stop_kind": stop_kind,
        "stopped_at_asia_shanghai": shanghai_now(now).isoformat(),
        "goal_status": goal_status_after_stop(),
    }
    if extra:
        payload["extra"] = extra
    return payload


def ledger_row_after_result(row: dict, result: dict, artifact_dir: str | None, now: datetime | None = None) -> dict:
    """Apply one collector result. Typed stops leave the host pending."""
    kind = result.get("kind")
    updated = dict(row)
    updated["updated_at_asia_shanghai"] = shanghai_now(now).isoformat()
    if kind in {"captured", "no_data"}:
        if result.get("stop_kind") in TYPED_STOPS:
            raise ValueError("typed stop cannot be stored as captured/no_data")
        if kind == "no_data" and not result.get("empty_table"):
            raise ValueError("no_data requires empty_table")
        updated["status"] = kind
        updated["rule"] = None
        updated["artifact_dir"] = artifact_dir
        updated["source_host"] = result.get("source_host")
        updated["final_url"] = result.get("final_url")
        updated["empty_table"] = bool(result.get("empty_table"))
        updated["keyword_count"] = len(result.get("keywords") or [])
        updated["window_label"] = result.get("window_label")
        updated["completeness"] = result.get("completeness", "legacy_unverified")
        return updated
    # Typed stop or unknown: host stays pending so coverage can resume.
    updated["status"] = "pending"
    return updated


def persist_artifact(out_dir: Path, host: str, payload: dict, raw_text: str = "") -> Path:
    dest = out_dir / host
    dest.mkdir(parents=True, exist_ok=True)
    from research_io import save_capture
    import shutil
    if (dest / "capture.json").exists() and not (dest / "runs").exists():
        legacy = dest / "runs" / "00000000-legacy"
        legacy.mkdir(parents=True)
        for old in ("capture.json", "search_overview.raw.txt"):
            if (dest / old).exists():
                shutil.copy2(dest / old, legacy / old)
        previous = json.loads((legacy / "capture.json").read_text())
        previous["raw_path"] = str((legacy / "search_overview.raw.txt").resolve())
        (legacy / "capture.json").write_text(json.dumps(previous, ensure_ascii=False, indent=2))
    save_capture(dest, payload, raw_text)
    raw_path = dest / "search_overview.raw.txt"
    raw_bytes = (raw_text or "").encode("utf-8")
    raw_path.write_bytes(raw_bytes)
    stored = dict(payload)
    stored["raw_path"] = str(raw_path)
    stored["raw_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
    (dest / "capture.json").write_text(
        json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return dest


def pack_paths(root: Path) -> dict:
    root = Path(root)
    return {
        "root": root,
        "ledger": root / "ledger" / "hosts.jsonl",
        "checkpoint": root / "ledger" / "checkpoint.json",
        "artifacts": root / "artifacts" / "search_overview",
        "goal": root / "GOAL.md",
    }


def inspect_gate(root: Path, now: datetime | None = None) -> dict:
    paths = pack_paths(root)
    checkpoint = load_checkpoint(paths["checkpoint"]) or {}
    rows = load_jsonl(paths["ledger"])
    resume_not_before = checkpoint.get("resume_not_before")
    stop_kind = checkpoint.get("stop_kind")
    open_gate = resume_gate_open(resume_not_before, now, stop_kind=stop_kind)
    next_host = next_pending_host(rows, checkpoint.get("next_host") if open_gate else None)
    if not open_gate:
        next_host = checkpoint.get("next_host") or next_host
    return {
        "action": "cover" if open_gate else "wait",
        "gate_open": open_gate,
        "today_asia_shanghai": shanghai_today(now),
        "resume_not_before": resume_not_before,
        "next_host": next_host,
        "stop_kind": stop_kind,
        "goal_status": "active",
        "pending": sum(1 for row in rows if row.get("status") == "pending"),
        "terminals": sum(1 for row in rows if row.get("status") in TERMINAL),
        "ledger_n": len(rows),
    }


def apply_and_persist(
    root: Path,
    rows: list[dict],
    host: str,
    result: dict,
    raw_text: str = "",
    now: datetime | None = None,
    v2: bool = False,
) -> tuple[list[dict], bool, dict | None]:
    paths = pack_paths(root)
    kind = result.get("kind")
    artifact = persist_artifact(paths["artifacts"], host, result, raw_text)
    out_rows = []
    found = False
    for row in rows:
        if row.get("host") == host:
            out_rows.append(ledger_row_after_result(row, result, str(artifact), now=now))
            found = True
        else:
            out_rows.append(row)
    if not found:
        raise KeyError(host)
    write_jsonl(paths["ledger"], out_rows)
    if kind in {"captured", "no_data"}:
        return out_rows, False, None
    stop_kind = result.get("stop_kind") or "unknown_stop"
    extra = {
        k: result.get(k)
        for k in ("error", "diagnostic", "stop_kind")
        if result.get(k) is not None
    }
    checkpoint = build_checkpoint(host, stop_kind, now=now, extra=extra or None)
    if v2:
        checkpoint.pop("goal_status", None)
        checkpoint["provider"] = "sim"
        if stop_kind != "quota_exhausted":
            checkpoint["resume_not_before"] = None
    write_checkpoint(paths["checkpoint"], checkpoint)
    return out_rows, True, checkpoint


def _patch_goal_next_action(goal_path: Path, next_action: str, now: datetime | None = None) -> None:
    if not goal_path.exists():
        return
    text = goal_path.read_text(encoding="utf-8")
    today = shanghai_today(now)
    lines = text.splitlines(keepends=True)
    out = []
    for line in lines:
        if line.startswith("status:"):
            out.append("status: active\n")
        elif line.startswith("updated:"):
            out.append(f"updated: {today}\n")
        elif line.startswith("next_action:"):
            out.append(f"next_action: {next_action}\n")
        else:
            out.append(line)
    goal_path.write_text("".join(out), encoding="utf-8")


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cover pending hosts with website Search Overview")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--check-gate", action="store_true")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--wait", type=int, default=90)
    parser.add_argument("--base-url", default="https://sim.3ue.co")
    parser.add_argument("--attach-existing", action="store_true")
    parser.add_argument("--cdp-target-id")
    parser.add_argument("--min-delay", type=float, default=35)
    parser.add_argument("--max-delay", type=float, default=55)
    parser.add_argument("--v2", action="store_true", help="Preserve caller goal; distinguish partial keyword coverage")
    parser.add_argument("--retry-intervention", action="store_true")
    args = parser.parse_args(argv)

    gate = inspect_gate(args.root)
    if args.v2:
        from research_io import gate_state
        cp = load_checkpoint(pack_paths(args.root)["checkpoint"]) or {}
        action = gate_state(cp, retry_intervention=args.retry_intervention)
        gate.update(action="cover" if action == "ready" else action, gate_open=action == "ready")
        gate.pop("goal_status", None)
    if args.check_gate or not gate["gate_open"]:
        json.dump(gate, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from human_pacing import human_pause, validate_delay_range
    from sw_search_overview import collect, open_mirror_tab

    validate_delay_range(args.min_delay, args.max_delay)
    paths = pack_paths(args.root)
    def update_goal(next_action):
        if not args.v2:
            _patch_goal_next_action(paths["goal"], next_action)
    rows = load_jsonl(paths["ledger"])
    if not next_pending_host(rows):
        print(json.dumps({"action": "coverage_pass_done" if args.v2 else "complete", "covered": 0,
                          "keyword_coverage_complete": False if args.v2 else None}))
        return 0
    tab = None
    covered = 0
    try:
        try:
            tab = open_mirror_tab(
                args.base_url,
                target_id=args.cdp_target_id,
                attach_existing=args.attach_existing,
            )
        except Exception as error:
            host = gate.get("next_host") or next_pending_host(rows)
            result = collect_error_result(host, error)
            _, _, checkpoint = apply_and_persist(args.root, rows, host, result, "", v2=args.v2)
            update_goal(next_action_for_checkpoint(checkpoint))
            json.dump(
                {
                    "action": "checkpoint",
                    **({} if args.v2 else {"goal_status": "active"}),
                    **checkpoint,
                    **sem_followup_payload(args.root),
                },
                sys.stdout,
                ensure_ascii=False,
                indent=2,
            )
            sys.stdout.write("\n")
            return 75
        while covered < args.limit:
            host = next_pending_host(rows, gate.get("next_host") if covered == 0 else None)
            if not host:
                break
            try:
                result, raw = collect(tab, host, wait=args.wait, base_url=args.base_url)
            except Exception as error:
                result, raw = collect_error_result(host, error), ""
            rows, should_stop, checkpoint = apply_and_persist(args.root, rows, host, result, raw, v2=args.v2)
            if should_stop:
                update_goal(next_action_for_checkpoint(checkpoint))
                json.dump(
                    {
                        "action": "checkpoint",
                        **({} if args.v2 else {"goal_status": "active"}),
                        **checkpoint,
                        **sem_followup_payload(args.root),
                    },
                    sys.stdout,
                    ensure_ascii=False,
                    indent=2,
                )
                sys.stdout.write("\n")
                return 75
            covered += 1
            gate["next_host"] = None
            if covered < args.limit and next_pending_host(rows):
                human_pause(args.min_delay, args.max_delay)
    finally:
        if tab is not None:
            tab.close()

    remaining = next_pending_host(rows)
    if remaining:
        update_goal(
            f"Continue so_coverage.py on {remaining}; keep status active",
        )
    else:
        update_goal(
            "Run verify_goal_state.py without --allow-pending; pending must be 0",
        )
    json.dump(
        {
            "action": "progress" if remaining else ("coverage_pass_done" if args.v2 else "complete"),
            "keyword_coverage_complete": False if args.v2 else None,
            **({} if args.v2 else {"goal_status": "active"}),
            "covered": covered,
            "next_host": remaining,
            "pending": sum(1 for row in rows if row.get("status") == "pending"),
            **sem_followup_payload(args.root),
        },
        sys.stdout,
        ensure_ascii=False,
        indent=2,
    )
    sys.stdout.write("\n")
    return 0


def main(argv=None):
    from research_io import provider_lock
    with provider_lock("sim"):
        return _main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
