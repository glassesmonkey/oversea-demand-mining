#!/usr/bin/env python3
"""Similarweb 网站 Search Overview 采集（镜像网站分析「搜索」报告）。

与 sw_overview.py 的分工：
- sw_overview.py：关键词 overview_2（单词月量/SW-KD）
- 本脚本：网站 search-overview（该域 Organic 来源词）。猜词 overview_2 不算网站覆盖。

必须 --base-url https://sim.3ue.co（官方站试用结束也不能用 overview_2 冒充）。
选站后若还不是搜索概况，点左侧「搜索」一次；已在 search-overview 且 key= 绑定则零点击。
网站表现不是采集目标。侧栏 href 的 key= 必须精确等于目标域名。
app.example.com 的 key 不能当成 example.com 已绑定。加载壳不是 typed no_data。

输出：进度走 stderr；数据走 stdout（JSON）。--out 时写 <host>.json，失败/空态另写 raw txt。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp import Tab, close_target
from similarweb_source import (
    SimilarwebSourceError,
    activation_url,
    require_matching_source,
    resolve_base_url,
    source_host,
)
from sim_3ue_ui import (
    MirrorExactWebsiteNotFound,
    MirrorSidebarNavigationError,
    MirrorUiError,
    MirrorUpstreamRateLimited,
    click_dashboard_similarweb_open,
    current_key_is_bound,
    mirror_widget_rate_limit_evidence,
    navigate_mirror_report_via_sidebar,
    parse_dashboard_quota,
    quick_search_bar_present,
    read_mirror_report_state,
    require_mirror_tab,
    select_exact_website,
    website_report_bind_status,
)

PERCENT_RE = re.compile(r"^(?:<\s*)?([\d.]+)%$")
ORGANIC_KEYWORD_ROW_LIMIT = 100
NUMBER_RE = re.compile(r"^(-?[\d,.]+(?:\.\d+)?)([KMB]?)$", re.I)
SEARCH_OVERVIEW_ROUTE_TOKEN = "search-overview"
FORBIDDEN_KEYWORD_ROUTE = "overview_2"

QUOTA_PATTERNS = [
    r"api calls quota exceeded",
    r"you(?:'|’)?ve reached your daily limit",
    r"daily (?:usage )?limit (?:has been )?reached",
    r"not enough daily credits",
    r"今日额度(?:已)?(?:用完|耗尽)",
    r"今日配额已经耗尽",
    r"每日(?:使用)?(?:额度|限额).{0,12}(?:达到|用完|耗尽)",
]
LOGIN_PATTERNS = [r"log in to similarweb", r"sign in to similarweb", r"登录 similarweb"]
INTERVENTION_PATTERNS = [r"verify you are human", r"checking your browser", r"人机验证", r"验证码"]
NO_DATA_PATTERNS = [
    r"没有足够的数据",
    r"未找到与该搜索匹配的内容",
    r"抱歉，未找到",
    r"not enough data",
]


def hash_route_path(url: str) -> str:
    fragment = urllib.parse.urlsplit(url or "").fragment
    if not fragment:
        return ""
    return urllib.parse.urlsplit(fragment).path.casefold()


def hash_key(url: str) -> str | None:
    fragment = urllib.parse.urlsplit(url or "").fragment
    if not fragment:
        return None
    keys = urllib.parse.parse_qs(urllib.parse.urlsplit(fragment).query).get("key") or []
    return keys[0] if len(keys) == 1 else None


def source_host_from_url(url: str) -> str:
    return (urllib.parse.urlsplit(url or "").hostname or "").casefold().rstrip(".")


def is_website_search_overview_url(url: str, host: str) -> bool:
    path = hash_route_path(url)
    if FORBIDDEN_KEYWORD_ROUTE in path:
        return False
    if SEARCH_OVERVIEW_ROUTE_TOKEN not in path:
        return False
    if source_host_from_url(url) != "sim.3ue.co":
        return False
    return hash_key(url) == host.casefold()


def normalized_lines(text: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", line.replace("\u00a0", " ")).strip()
        for line in (text or "").splitlines()
        if line.strip()
    ]


def parse_number(value: str | None) -> float | None:
    if not value or value in {"-", "N/A", "NaN", "新"}:
        return None
    match = NUMBER_RE.match(value.replace(" ", ""))
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    multiplier = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[match.group(2).upper()]
    return number * multiplier


def parse_percent(value: str | None) -> float | None:
    if not value or value in {"-", "N/A", "NaN"}:
        return None
    match = PERCENT_RE.match(value.replace(" ", ""))
    return float(match.group(1)) if match else None


def detect_stop_kind(text: str) -> str | None:
    blob = text or ""
    for pattern in QUOTA_PATTERNS:
        if re.search(pattern, blob, flags=re.I):
            return "quota_exhausted"
    for pattern in LOGIN_PATTERNS:
        if re.search(pattern, blob, flags=re.I):
            return "login_required"
    for pattern in INTERVENTION_PATTERNS:
        if re.search(pattern, blob, flags=re.I):
            return "requires_intervention"
    if "您的试用期已结束" in blob or "trial has ended" in blob.casefold():
        return "trial_ended"
    return None


def parse_brand_split(lines: list[str]) -> dict:
    anchors = [i for i, line in enumerate(lines) if line in {"品牌 vs.非品牌", "品牌流量"}]
    if not anchors:
        return {"brand_percent": None, "nonbrand_percent": None}
    segment = lines[anchors[-1] : anchors[-1] + 20]
    return {
        "brand_percent": _next_percent(segment, "品牌"),
        "nonbrand_percent": _next_percent(segment, "非品牌"),
    }


def _next_percent(lines: list[str], label: str) -> float | None:
    try:
        start = lines.index(label) + 1
    except ValueError:
        return None
    for line in lines[start : start + 6]:
        parsed = parse_percent(line)
        if parsed is not None:
            return parsed
    return None


def parse_organic_keywords(text: str) -> list[dict]:
    lines = normalized_lines(text)
    try:
        start = lines.index("热门非品牌关键词")
    except ValueError:
        try:
            start = next(
                i for i, line in enumerate(lines)
                if "top organic non-branded" in line.casefold()
            )
        except StopIteration:
            return []
    end = len(lines)
    for marker in ("探索竞争对手的策略", "付费登录页"):
        try:
            end = min(end, lines.index(marker, start + 1))
        except ValueError:
            pass
    section = lines[start:end]
    try:
        cursor = section.index("有机 vs 付费") + 1
    except ValueError:
        return []
    rows = []
    while cursor + 5 < len(section):
        keyword = section[cursor]
        clicks = parse_number(section[cursor + 1])
        share = parse_percent(section[cursor + 2])
        yoy = section[cursor + 3]
        organic = parse_percent(section[cursor + 4])
        paid = parse_percent(section[cursor + 5])
        if clicks is None or share is None or organic is None or paid is None:
            cursor += 1
            continue
        rows.append(
            {
                "keyword": keyword,
                "site_search_clicks_window": clicks,
                "site_search_traffic_share_percent": share,
                "yoy_raw": yoy,
                "organic_share_percent": organic,
                "paid_share_percent": paid,
            }
        )
        cursor += 6
    return merge_organic_keyword_rows(rows)


def merge_organic_keyword_rows(*batches, limit: int = ORGANIC_KEYWORD_ROW_LIMIT) -> list[dict]:
    """Keep first occurrence of each keyword, up to the Search Overview page size."""
    seen: set[str] = set()
    out: list[dict] = []
    for batch in batches:
        for row in batch or []:
            keyword = str(row.get("keyword") or "").strip()
            key = keyword.casefold()
            if not keyword or key in seen:
                continue
            seen.add(key)
            out.append(row)
            if len(out) >= limit:
                return out
    return out


def parse_window_label(text: str) -> str | None:
    match = re.search(
        r"(Last 28 days|过去 28 天|[A-Za-z]+ \d{4} - [A-Za-z]+ \d{4})",
        text or "",
    )
    return match.group(1) if match else None


def search_metrics_present(text: str) -> bool:
    lines = normalized_lines(text)
    try:
        start = lines.index("搜索流量")
    except ValueError:
        return False
    for line in lines[start + 1 : start + 8]:
        if line in {"自然流量", "付费流量"}:
            return False
        if parse_number(line) is not None or parse_percent(line) is not None:
            return True
    return False


def overview_settled(text: str) -> bool:
    if any(re.search(p, text or "", flags=re.I) for p in NO_DATA_PATTERNS):
        return True
    if parse_organic_keywords(text):
        return True
    if search_metrics_present(text):
        return True
    lines = normalized_lines(text)
    if "热门非品牌关键词" in lines and "有机 vs 付费" in lines:
        return True
    return False


def classify_rendered_overview(text: str, url: str, host: str, *, widget_429: bool) -> dict:
    stop = detect_stop_kind(text)
    if stop:
        return {"kind": "stop", "stop_kind": stop, "empty_table": False, "keywords": []}
    if widget_429:
        return {
            "kind": "stop",
            "stop_kind": "upstream_rate_limited",
            "empty_table": False,
            "keywords": [],
        }
    page_host = source_host_from_url(url)
    if page_host and page_host != "sim.3ue.co":
        return {
            "kind": "stop",
            "stop_kind": "cross_host",
            "empty_table": False,
            "keywords": [],
        }
    if not is_website_search_overview_url(url, host):
        return {
            "kind": "stop",
            "stop_kind": "unbound_or_wrong_report",
            "empty_table": False,
            "keywords": [],
        }
    if website_report_bind_status(url, host, "search_overview") != "bound":
        return {
            "kind": "stop",
            "stop_kind": "unbound_or_wrong_report",
            "empty_table": False,
            "keywords": [],
        }
    if host.casefold() not in (text or "").casefold():
        return {
            "kind": "stop",
            "stop_kind": "body_unbound",
            "empty_table": False,
            "keywords": [],
        }
    keywords = parse_organic_keywords(text)
    if keywords:
        return {
            "kind": "captured",
            "stop_kind": None,
            "empty_table": False,
            "keywords": keywords,
        }
    if not overview_settled(text):
        return {
            "kind": "unsettled",
            "stop_kind": None,
            "empty_table": False,
            "keywords": [],
        }
    no_data_hit = any(re.search(p, text or "", flags=re.I) for p in NO_DATA_PATTERNS)
    if no_data_hit or search_metrics_present(text) or "有机 vs 付费" in normalized_lines(text):
        return {
            "kind": "no_data",
            "stop_kind": None,
            "empty_table": True,
            "keywords": [],
        }
    return {
        "kind": "unsettled",
        "stop_kind": None,
        "empty_table": False,
        "keywords": [],
    }


def collect(tab, domain: str, wait: int = 90, base_url=None) -> tuple[dict, str]:
    domain = str(domain or "").strip().lower()
    if not domain or "/" in domain or " " in domain:
        raise MirrorUiError(f"invalid website domain: {domain!r}")
    selected_base = resolve_base_url(base_url)
    if source_host(selected_base) != "sim.3ue.co":
        raise SimilarwebSourceError(
            "website Search Overview requires --base-url https://sim.3ue.co"
        )
    require_mirror_tab(tab)
    if hasattr(tab, "enable_network"):
        tab.enable_network()
    cursor = tab.network_response_cursor() if hasattr(tab, "network_response_cursor") else 0

    selection = select_exact_website(tab, domain, timeout=wait)
    nav = navigate_mirror_report_via_sidebar(
        tab, "search_overview", domain, timeout=wait
    )

    deadline = time.time() + wait
    classified = {"kind": "unsettled", "stop_kind": None, "empty_table": False, "keywords": []}
    state = {"url": "", "text": "", "title": ""}
    rate = None
    while time.time() < deadline:
        rate = mirror_widget_rate_limit_evidence(tab, cursor)
        state = read_mirror_report_state(tab)
        require_matching_source(state["url"], selected_base)
        classified = classify_rendered_overview(
            state["text"],
            state["url"],
            domain,
            widget_429=bool(rate),
        )
        if classified.get("kind") != "unsettled":
            break
        time.sleep(2)

    snapshots = [dict(state)]
    if classified.get("kind") == "captured":
        keywords = list(classified.get("keywords") or [])
        for _ in range(8):
            if len(keywords) >= ORGANIC_KEYWORD_ROW_LIMIT:
                break
            if hasattr(tab, "js"):
                tab.js(
                    "window.scrollBy(0,900);"
                    "document.querySelectorAll('.swTable-scrollable,[class*=scroll]')"
                    ".forEach(e=>e.scrollTop+=900);"
                )
            time.sleep(1)
            state = read_mirror_report_state(tab)
            snapshots.append(dict(state))
            rate = mirror_widget_rate_limit_evidence(tab, cursor)
            current = classify_rendered_overview(state["text"], state["url"], domain, widget_429=bool(rate))
            if current.get("kind") == "stop":
                classified = current
                break
            keywords = merge_organic_keyword_rows(
                keywords, parse_organic_keywords(state.get("text") or "")
            )
        classified["keywords"] = keywords

    if classified.get("kind") == "unsettled":
        classified = {
            "kind": "stop",
            "stop_kind": "timeout_or_unrecognized",
            "empty_table": False,
            "keywords": [],
        }

    classified.update(
        {
            "host": domain,
            "final_url": state["url"],
            "source_base_url": selected_base,
            "source_host": source_host_from_url(state["url"]) or source_host(selected_base),
            "title": state.get("title"),
            "window_label": parse_window_label(state["text"]),
            "brand_split": parse_brand_split(normalized_lines(state["text"])),
            "selection": selection,
            "navigation": nav,
            "widget_429": bool(rate),
            "bind_status": website_report_bind_status(
                state["url"], domain, "search_overview"
            ),
            "current_key_bound": current_key_is_bound(state["url"], domain),
        }
    )
    classified.update(report_type="search_overview_summary", scope="first_100_filtered_keywords",
                      captured_count=len(classified.get("keywords") or []), reported_total=None,
                      completeness="partial", stop_reason=classified.get("stop_kind") or "summary_not_full_table",
                      snapshot_count=len(snapshots))
    # All scrolled segments remain in the raw evidence, not only the final viewport.
    from research_io import safe_url
    for snapshot in snapshots:
        snapshot["url"] = safe_url(snapshot.get("url", ""))
    return classified, "\n\n".join(f"--- viewport {i+1} ---\n{x.get('text','')}" for i,x in enumerate(snapshots))


def _safe_host_name(domain: str) -> str:
    return re.sub(r"[^\w.-]+", "_", domain).strip("._") or "host"


def sim_page_targets(targets: object) -> list[dict]:
    """Pick CDP page targets that are already on sim.3ue.co."""
    hits = []
    rows = targets if isinstance(targets, list) else []
    for target in rows:
        if not isinstance(target, dict):
            continue
        url = str(target.get("url") or "")
        if target.get("type") == "page" and "sim.3ue.co" in url:
            hits.append(target)
    return hits


def list_sim_tabs(port: int = 9222) -> list[dict]:
    import urllib.request

    raw = json.load(
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10)
    )
    return sim_page_targets(raw)


def list_dash_tabs(port: int = 9222) -> list[dict]:
    import urllib.request

    raw = json.load(
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10)
    )
    hits = []
    for target in raw if isinstance(raw, list) else []:
        if not isinstance(target, dict):
            continue
        url = str(target.get("url") or "")
        if target.get("type") == "page" and "dash.3ue.co" in url:
            hits.append(target)
    return hits


def _attach_first_healthy(
    targets: list[dict],
    *,
    probe_timeout: int = 8,
    require_quick_search: bool = False,
):
    for target in targets:
        tab = None
        try:
            tab = Tab.attach_existing(target["id"])
            tab = _enable_healthy_tab(tab, probe_timeout=probe_timeout)
            if require_quick_search and not quick_search_bar_present(
                tab, timeout=probe_timeout
            ):
                try:
                    tab.close()
                except Exception:
                    pass
                continue
            return tab
        except TimeoutError:
            if tab is not None:
                try:
                    tab.close()
                except Exception:
                    pass
    return None


def _wait_new_healthy_sim_tab(known_ids: set[str], timeout: int = 60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        newcomers = [target for target in list_sim_tabs() if target.get("id") not in known_ids]
        tab = _attach_first_healthy(newcomers, require_quick_search=True)
        if tab is not None:
            return tab
        time.sleep(2)
    raise MirrorUiError("no healthy sim.3ue.co tab after dashboard 打开")


def require_dashboard_quota_available(tab) -> dict:
    parsed = parse_dashboard_quota(str(tab.js("document.body.innerText", timeout=20) or ""))
    exhausted = bool(parsed.get("explicit_quota_exhaustion_marker")) or parsed.get("api_quota_available") is False
    if exhausted:
        raise MirrorUiError(
            "similarweb quota exhausted",
            diagnostic={
                "stop_kind": "quota_exhausted",
                "api_quota_displayed": parsed.get("api_quota_displayed"),
                "api_quota_percent_semantics": parsed.get("api_quota_percent_semantics"),
                "explicit_quota_exhaustion_marker": parsed.get("explicit_quota_exhaustion_marker"),
                "api_quota_available": parsed.get("api_quota_available"),
            },
        )
    return parsed


def _enable_healthy_tab(tab, *, probe_timeout: int = 8) -> Tab:
    tab.enable()
    tab.js("1", timeout=probe_timeout)
    tab.enable_network()
    return tab


def open_mirror_tab(
    base_url: str,
    *,
    target_id: str | None = None,
    attach_existing: bool = False,
) -> Tab:
    if target_id:
        tab = Tab.attach_existing(target_id)
        return _enable_healthy_tab(tab)
    known_sim = {target["id"] for target in list_sim_tabs()}
    if attach_existing:
        healthy = _attach_first_healthy(list_sim_tabs(), require_quick_search=True)
        if healthy is not None:
            return healthy
        for target in list_sim_tabs():
            try:
                close_target(target["id"])
            except Exception:
                pass
        dash = _attach_first_healthy(list_dash_tabs())
        if dash is not None:
            require_dashboard_quota_available(dash)
            click_dashboard_similarweb_open(dash)
            return _wait_new_healthy_sim_tab(set())
    tab = Tab(activation_url(base_url), wait_after_create=8)
    _enable_healthy_tab(tab)
    href = str(tab.js("location.href", timeout=20) or "")
    if "sim.3ue.co" in href:
        return tab
    if "dash.3ue.co" in href:
        click_dashboard_similarweb_open(tab)
        return _wait_new_healthy_sim_tab(known_sim)
    tab.goto(activation_url(base_url), wait=8)
    return tab


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Similarweb 网站 Search Overview 采集（镜像 search-overview）"
    )
    ap.add_argument("domain", help="目标域名，如 alphametri.co")
    ap.add_argument("--out", help="落盘目录（<host>.json；空态/失败另写 raw txt）")
    ap.add_argument("--wait", type=int, default=90, help="渲染等待上限秒数（默认 90）")
    ap.add_argument(
        "--base-url",
        help="Similarweb UI 来源；网站搜索概况必须是 https://sim.3ue.co",
    )
    ap.add_argument("--cdp-target-id", help="附着已授权的现有 sim.3ue.co 标签")
    ap.add_argument(
        "--attach-existing",
        action="store_true",
        help="优先附着已打开的 sim.3ue.co 页，避免新标签丢掉镜像登录态",
    )
    args = ap.parse_args(argv)
    base_url = resolve_base_url(args.base_url)
    domain = args.domain.strip().lower()

    out = {}
    raw = ""
    tab = None
    try:
        tab = open_mirror_tab(
            base_url,
            target_id=args.cdp_target_id,
            attach_existing=args.attach_existing,
        )
    except TimeoutError as error:
        print(f"FAIL cdp_timeout {error}", file=sys.stderr)
        out = {
            "kind": "stop",
            "stop_kind": "cdp_timeout",
            "host": domain,
            "error": str(error)[:200],
            "source_base_url": base_url,
            "source_host": source_host(base_url),
        }
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            safe = _safe_host_name(domain)
            path = os.path.join(args.out, f"{safe}.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(out, fh, ensure_ascii=False, indent=1)
            print(f"saved -> {path}", file=sys.stderr)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 75
    try:
        tab.enable()
        try:
            out, raw = collect(tab, domain, wait=args.wait, base_url=base_url)
        except MirrorExactWebsiteNotFound as error:
            print(f"FAIL exact_website_not_found {error}", file=sys.stderr)
            out = {
                "kind": "stop",
                "stop_kind": "exact_website_not_found",
                "host": domain,
                "diagnostic": getattr(error, "diagnostic", None),
                "source_base_url": base_url,
                "source_host": source_host(base_url),
            }
        except MirrorSidebarNavigationError as error:
            print(f"FAIL sidebar {error}", file=sys.stderr)
            diagnostic = getattr(error, "diagnostic", None) or {}
            stop_kind = "sidebar_failed"
            if diagnostic.get("phase") == "sidebar_href_stale_key":
                stop_kind = "sidebar_href_stale_key"
            elif diagnostic.get("phase") == "current_key_not_bound":
                stop_kind = "unbound_or_wrong_report"
            out = {
                "kind": "stop",
                "stop_kind": stop_kind,
                "host": domain,
                "error": str(error)[:500],
                "diagnostic": diagnostic,
                "source_base_url": base_url,
                "source_host": source_host(base_url),
            }
        except MirrorUpstreamRateLimited as error:
            print(f"FAIL 429 {error}", file=sys.stderr)
            out = {
                "kind": "stop",
                "stop_kind": "upstream_rate_limited",
                "host": domain,
                "diagnostic": getattr(error, "diagnostic", None),
                "source_base_url": base_url,
                "source_host": source_host(base_url),
            }
        except TimeoutError as error:
            print(f"FAIL cdp_timeout {error}", file=sys.stderr)
            out = {
                "kind": "stop",
                "stop_kind": "cdp_timeout",
                "host": domain,
                "error": str(error)[:200],
                "source_base_url": base_url,
                "source_host": source_host(base_url),
            }
        except (MirrorUiError, SimilarwebSourceError, RuntimeError) as error:
            print(f"FAIL {error}", file=sys.stderr)
            out = {
                "kind": "stop",
                "stop_kind": "selection_failed",
                "host": domain,
                "error": str(error)[:500],
                "source_base_url": base_url,
                "source_host": source_host(base_url),
            }
    finally:
        if tab is not None:
            tab.close()

    kind = out.get("kind")
    print(
        f"{domain} kind={kind} stop={out.get('stop_kind')} "
        f"keys={len(out.get('keywords') or [])} bind={out.get('bind_status')}",
        file=sys.stderr,
    )
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        safe = _safe_host_name(domain)
        from research_io import save_capture
        save_capture(os.path.join(args.out, safe), out, raw)
        path = os.path.join(args.out, f"{safe}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(f"saved -> {path}", file=sys.stderr)
        if True:  # Successful captures need raw evidence as well.
            raw_path = os.path.join(args.out, f"{safe}.raw.txt")
            with open(raw_path, "w", encoding="utf-8") as fh:
                fh.write(raw)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if kind in {"captured", "no_data"}:
        return 0
    return 75


if __name__ == "__main__":
    raise SystemExit(main())
