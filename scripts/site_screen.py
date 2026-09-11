#!/usr/bin/env python3
"""Growth-list site coarse-screen. Pattern + named excludes; not a product go/no-go.

Does not apply Organic-share SEO health gates. Login subdomains are skipped only
when the parent host is in the same queue (or the title is a login wall).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ALLOWED_EXCLUDE_RULES = frozenset(
    {
        "iptv_piracy",
        "adult",
        "gambling",
        "proxy_vpn",
        "cracked_recharge",
        "suspicious_pay",
        "crypto_casino_explorer",
        "lending_bank",
        "big_brand",
        "news_media",
        "empty_shell_spike",
        "downloader_tos",
        "login_subdomain_skip",
    }
)

LOGIN_LABELS = frozenset({"app", "login", "account", "auth"})
SHANGHAI = ZoneInfo("Asia/Shanghai")

BIG_BRAND_HOSTS = frozenset(
    {
        "wenxin.baidu.com",
        "notebook.google.com",
        "impacto.google",
        "crisisresilience.google",
        "jdai.jd.com",
        "money.x.com",
        "docs.volcengine.com",
        "sgsurveys.nielseniq.com",
        "openai.devpost.com",
        "cockroachdb-ai.devpost.com",
        "nvtyhjktzgo.feishu.cn",
        "wcnzccz0uzhl.feishu.cn",
        "visit.aieverythingabudhabi.com",
        "competition.viettel.vn",
    }
)

NEWS_HOSTS = frozenset(
    {
        "etnownews.com",
        "kocpc.com.tw",
        "notebook.yesky.com",
    }
)

EMPTY_SHELL_HOSTS = frozenset({"fitpractise.com"})

SUSPICIOUS_PAY_HOSTS = frozenset(
    {
        "miha.ftykh.top",
        "pay.hhdgdh.top",
        "pay.sbbbbbbbbb.xyz",
    }
)

LENDING_BANK_HOSTS = frozenset(
    {
        "mopss.mcb.com.pk",
        "credityes.com.ua",
    }
)

DOWNLOAD_PLATFORMS = (
    "youtube",
    "youtu.be",
    "instagram",
    "tiktok",
    "facebook",
    "fb.watch",
    "twitter",
    "threads",
    "snapchat",
    "pinterest",
    "linkedin",
    "vimeo",
    "twitch",
    "soundcloud",
    "spotify",
    "netflix",
    "suno",
    "capcut",
)

DOWNLOAD_ACTIONS = (
    "downloader",
    "download",
    "to mp3",
    "to mp4",
    "to-mp3",
    "to-mp4",
    "reel saver",
    "reels saver",
)

PLATFORM_WORD_RE = re.compile(
    r"\b(youtube|youtu\.be|yt|instagram|insta|ig|tiktok|facebook|twitter|"
    r"threads|snapchat|pinterest|linkedin|vimeo|twitch|soundcloud|spotify|"
    r"netflix|suno|capcut)\b",
    re.I,
)
ACTION_WORD_RE = re.compile(r"\b(download(?:er)?s?|saver|to[\s-]?mp[34])\b", re.I)
REEL_DOWNLOAD_RE = re.compile(
    r"\breels?\b.{0,24}\b(download(?:er)?s?|saver|down)\b|"
    r"\b(download(?:er)?s?|saver|down).{0,24}\breels?\b",
    re.I,
)

LOGIN_TITLE_MARKERS = (
    "log in ·",
    "log in -",
    "login -",
    "login to ",
    "sign in -",
    "sign in ·",
    "sign in to ",
)


def parent_host(host: str) -> str | None:
    host = (host or "").strip().lower().rstrip(".")
    labels = host.split(".")
    if len(labels) < 3:
        return None
    if labels[0] not in LOGIN_LABELS:
        return None
    return ".".join(labels[1:])


def is_downloader_tos(host: str = "", title: str = "") -> bool:
    blob = f"{host} {title}".lower()
    has_platform = any(token in blob for token in DOWNLOAD_PLATFORMS)
    has_action = any(token in blob for token in DOWNLOAD_ACTIONS)
    if has_platform and has_action:
        return True
    if PLATFORM_WORD_RE.search(blob) and ACTION_WORD_RE.search(blob):
        return True
    return bool(REEL_DOWNLOAD_RE.search(blob))


def _login_title(title: str) -> bool:
    text = (title or "").lower()
    return any(marker in text for marker in LOGIN_TITLE_MARKERS)


def classify(
    host: str,
    title: str = "",
    *,
    june=None,
    july=None,
    domain_rating=None,
    registration_date: str = "",
    queued_hosts=None,
) -> dict:
    host = (host or "").strip().lower()
    title = title or ""
    blob = f"{host} {title}".lower()
    queued = {h.strip().lower() for h in (queued_hosts or []) if h}

    if host in BIG_BRAND_HOSTS or host.endswith(".feishu.cn") or host.endswith(".devpost.com"):
        return _exclude("big_brand")
    if host in NEWS_HOSTS:
        return _exclude("news_media")
    if host in EMPTY_SHELL_HOSTS:
        return _exclude("empty_shell_spike")
    if host in SUSPICIOUS_PAY_HOSTS:
        return _exclude("suspicious_pay")
    if host in LENDING_BANK_HOSTS:
        return _exclude("lending_bank")
    if "iptv" in blob or "m3u" in blob:
        return _exclude("iptv_piracy")
    if any(tok in blob for tok in ("vpn", "shadowsocks", "buy private prox")):
        return _exclude("proxy_vpn")
    if any(tok in blob for tok in ("casino", "crypto gambling", "slot games", "apkcasinos")):
        return _exclude("gambling")
    if any(tok in blob for tok in ("ai girlfriend", "uncensored", "decensored", "porn", "sex ")):
        return _exclude("adult")
    if any(tok in blob for tok in ("apk download", "gpt recharge", "cracked")):
        return _exclude("cracked_recharge")
    if "blockscout" in host or "crypto casino" in blob:
        return _exclude("crypto_casino_explorer")
    if any(tok in blob for tok in ("quick credit", "credit to the card")):
        return _exclude("lending_bank")
    if is_downloader_tos(host, title):
        return _exclude("downloader_tos")

    parent = parent_host(host)
    if parent is not None and (parent in queued or _login_title(title)):
        return _exclude("login_subdomain_skip")

    if _empty_spike(title, june, july, domain_rating, registration_date):
        return _exclude("empty_shell_spike")
    return {"status": "pending", "rule": None}


def _empty_spike(title, june, july, domain_rating, registration_date: str) -> bool:
    if (title or "").strip().lower() not in {"home", "home - subapi", ""}:
        return False
    try:
        june_n = float(june or 0)
        july_n = float(july or 0)
        dr = float(domain_rating or 0)
    except (TypeError, ValueError):
        return False
    return june_n < 100 and july_n > 100_000 and dr < 5 and str(registration_date).startswith("2026")


def _exclude(rule: str) -> dict:
    if rule not in ALLOWED_EXCLUDE_RULES:
        raise ValueError(rule)
    return {"status": "exclude", "rule": rule}


def reclassify_ledger_row(row: dict, unique_by_host: dict, queued_hosts) -> dict:
    host = row["host"]
    rec = unique_by_host.get(host) or {}
    title = row.get("title") or rec.get("title") or ""
    decision = classify(
        host,
        title,
        june=rec.get("june_2026_traffic"),
        july=rec.get("july_2026_traffic"),
        domain_rating=rec.get("domain_rating"),
        registration_date=rec.get("registration_date") or "",
        queued_hosts=queued_hosts,
    )
    if decision["status"] != "exclude" or row.get("status") == "exclude":
        return row
    updated = dict(row)
    updated["status"] = "exclude"
    updated["rule"] = decision["rule"]
    updated["updated_at_asia_shanghai"] = datetime.now(SHANGHAI).isoformat()
    return updated


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Growth-list site coarse-screen")
    parser.add_argument("--host")
    parser.add_argument("--title", default="")
    parser.add_argument("--hosts-jsonl", type=Path)
    parser.add_argument("--apply-ledger", type=Path)
    parser.add_argument("--unique", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    if args.host:
        queued = None
        if args.unique:
            queued = {row["host"] for row in _load_jsonl(args.unique)}
        result = classify(args.host, args.title, queued_hosts=queued)
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    if args.apply_ledger:
        if not args.unique:
            parser.error("--apply-ledger requires --unique")
        unique_rows = _load_jsonl(args.unique)
        queued = {row["host"] for row in unique_rows}
        unique_by_host = {row["host"]: row for row in unique_rows}
        rows = _load_jsonl(args.apply_ledger)
        out_rows = [reclassify_ledger_row(row, unique_by_host, queued) for row in rows]
        dest = args.out or args.apply_ledger
        _write_jsonl(dest, out_rows)
        flipped = [
            row["host"]
            for row, old in zip(out_rows, rows)
            if row.get("status") == "exclude" and old.get("status") != "exclude"
        ]
        json.dump(
            {"n": len(out_rows), "newly_excluded": flipped, "newly_excluded_n": len(flipped)},
            sys.stdout,
            ensure_ascii=False,
            indent=2,
        )
        sys.stdout.write("\n")
        return 0

    if args.hosts_jsonl:
        rows = _load_jsonl(args.hosts_jsonl)
        queued = {row["host"] for row in rows}
        out = []
        for rec in rows:
            decision = classify(
                rec["host"],
                rec.get("title") or "",
                june=rec.get("june_2026_traffic"),
                july=rec.get("july_2026_traffic"),
                domain_rating=rec.get("domain_rating"),
                registration_date=rec.get("registration_date") or "",
                queued_hosts=queued,
            )
            out.append({**rec, **decision})
        if args.out:
            _write_jsonl(args.out, out)
        json.dump(
            {
                "n": len(out),
                "exclude": sum(1 for row in out if row["status"] == "exclude"),
                "pending": sum(1 for row in out if row["status"] == "pending"),
            },
            sys.stdout,
            ensure_ascii=False,
            indent=2,
        )
        sys.stdout.write("\n")
        return 0

    parser.error("provide --host, --hosts-jsonl, or --apply-ledger")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
