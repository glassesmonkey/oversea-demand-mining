#!/usr/bin/env python3
"""Verified UI-only helpers for the tab-bound sim.3ue.co mirror session."""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

from similarweb_source import (
    hash_route_path,
    hash_route_query_params,
    url_matches_source,
)


MIRROR_BASE_URL = "https://sim.3ue.co"
QUICK_SEARCH_PLACEHOLDER = "搜索任何网站、关键词或报告"
HOME_SEARCH_CONTAINER = "Activation-home-search-bar-container"
QUICK_SEARCH_WEBSITE_SECTION = "quick-search-tab-all-websites"
QUICK_SEARCH_BAR = "quick-search-bar"
STALE_IDENTICAL_QUERY_RESTART_SECONDS = 8.0


def _quick_search_input_js(placeholder_json: str) -> str:
    """Prefer the overlay Quick Search input over the activation-home search box."""
    home = _js_string(HOME_SEARCH_CONTAINER)
    return (
        "const p=%s;"
        "const inputs=[...document.querySelectorAll('input')].filter(e=>e.placeholder===p);"
        "const e=inputs.find(el=>!el.closest('[data-automation='+%s+']'))||inputs[0];"
    ) % (placeholder_json, home)
DASHBOARD_HOST = "dash.3ue.co"


class MirrorUiError(RuntimeError):
    """Mirror UI failure with optional structured, persistence-safe evidence."""

    def __init__(self, message: str, *, diagnostic: dict | None = None):
        super().__init__(message)
        self.diagnostic = diagnostic


class MirrorExactWebsiteNotFound(MirrorUiError):
    """Quick Search did not expose an exact website suggestion before timeout."""


class MirrorSidebarNavigationError(MirrorUiError):
    """Visible sidebar report navigation could not uniquely bind the target report."""


class MirrorUpstreamRateLimited(MirrorUiError):
    """A mirror widget request returned HTTP 429 during the current operation."""


MIRROR_SIDEBAR_REPORTS = {
    "website_performance": {
        "labels": ("网站表现", "Website Performance"),
        "route_tokens": ("website-performance",),
    },
    "search_overview": {
        "labels": ("搜索", "Search"),
        "route_tokens": ("search-overview",),
    },
    "traffic_channels": {
        "labels": ("流量来源渠道", "Traffic Channels"),
        "route_tokens": ("traffic-overview",),
    },
    "website_keywords": {
        "labels": ("网站关键词", "Website Keywords"),
        "route_tokens": ("website-keyword",),
    },
}
SIDEBAR_CLICKABLE_SELECTOR = (
    'a,button,[role="button"],[role="link"],[role="menuitem"],[role="treeitem"]'
)
# Quota is charged per opened report. Selection succeeds on any of these;
# do not wait for 网站表现 or reload into it.
BINDABLE_WEBSITE_REPORT_TOKENS = (
    "website-performance",
    "search-overview",
    "traffic-overview",
    "website-keyword",
    "organicsearch",
)
FINDWORD_FORBIDDEN_CAPTURE_TOKENS = (
    "website-performance",
    "landing-pages",
    "overview_2",
    "search-overview",
)
WEBSITE_KEYWORDS_HASH_PATH = "/organicsearch/pageAnalysis/website-keyword-v2/*/999/1m"


def selected_website_report_ready(url: object, text: object, domain: str) -> bool:
    """True when key=, body, and a real website report are bound. Not 网站表现-only."""
    host = str(domain or "").strip().lower()
    if not host:
        return False
    if not url_matches_source(url, MIRROR_BASE_URL):
        return False
    if hash_route_query_params(url).get("key", []) != [host]:
        return False
    if host not in str(text or "").casefold():
        return False
    path = hash_route_path(url).casefold()
    return any(token in path for token in BINDABLE_WEBSITE_REPORT_TOKENS)


def _selection_result(domain: str, url: object, mode: str) -> dict:
    return {
        "status": "selected",
        "domain": domain,
        "final_url": url,
        "selection_mode": mode,
        "selected_at_asia_shanghai": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
    }


def _js_string(value: object) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def require_mirror_tab(tab) -> str:
    current_url = tab.js("location.href", timeout=20)
    if not url_matches_source(current_url, MIRROR_BASE_URL):
        raise MirrorUiError(f"authorized target is not on sim.3ue.co: {current_url!r}")
    return current_url


def website_suggestion_section_present(tab) -> bool:
    return bool(
        tab.js(
            "!!document.querySelector('[data-automation=%s]')"
            % _js_string(QUICK_SEARCH_WEBSITE_SECTION),
            timeout=20,
        )
    )


def quick_search_bar_present(tab, *, timeout: int = 8) -> bool:
    """Header Quick Search control. activation-home search box does not count."""
    try:
        return bool(
            tab.js(
                "!!document.querySelector('[data-automation=%s]')"
                % _js_string(QUICK_SEARCH_BAR),
                timeout=timeout,
            )
        )
    except TimeoutError:
        return False


def open_header_quick_search(tab) -> bool:
    """Open the header Quick Search overlay; do not use the activation-home search box."""
    if website_suggestion_section_present(tab):
        return True
    return bool(
        tab.js(
            (
                "(()=>{const bar=document.querySelector('[data-automation=%s]');"
                "if(!bar)return false;bar.click();return true})()"
            )
            % _js_string(QUICK_SEARCH_BAR),
            timeout=20,
        )
    )


def replace_quick_search_value(tab, domain: str) -> str:
    """Replace the controlled Quick Search value through the focused UI input."""
    placeholder = _js_string(QUICK_SEARCH_PLACEHOLDER)
    selected = tab.js(
        (
            "(()=>{%sif(!e)return null;e.focus();e.select();"
            "return {value:e.value,start:e.selectionStart,end:e.selectionEnd}})()"
        )
        % _quick_search_input_js(placeholder),
        timeout=20,
    )
    if not isinstance(selected, dict):
        raise MirrorUiError("mirror Quick Search input could not be focused and selected")
    before = str(selected.get("value") or "")
    if selected.get("start") != 0 or selected.get("end") != len(before):
        raise MirrorUiError("mirror Quick Search input value could not be fully selected")

    response = tab.send("Input.insertText", {"text": domain}, timeout=20)
    if response.get("error"):
        raise MirrorUiError(f"mirror Quick Search typing failed: {response['error']}")
    observed = tab.js(
        (
            "(()=>{%sreturn e?e.value:null})()"
        )
        % _quick_search_input_js(placeholder),
        timeout=20,
    )
    if observed != domain:
        raise MirrorUiError(
            "mirror Quick Search value mismatch after replacement: "
            f"expected {domain!r}, observed {observed!r}"
        )
    return observed


def read_quick_search_value(tab) -> str | None:
    """Read the overlay Quick Search input; None if the input is not present."""
    placeholder = _js_string(QUICK_SEARCH_PLACEHOLDER)
    observed = tab.js(
        (
            "(()=>{%sreturn e?e.value:null})()"
        )
        % _quick_search_input_js(placeholder),
        timeout=20,
    )
    if observed is None:
        return None
    return str(observed)


def preserve_or_replace_quick_search_value(tab, domain: str) -> str:
    """Keep an identical in-flight query so slow mirror suggestions are not restarted."""
    observed = read_quick_search_value(tab)
    if observed == domain:
        return observed
    return replace_quick_search_value(tab, domain)


def mirror_widget_rate_limit_evidence(tab, cursor: int) -> dict | None:
    """Return bounded, credential-free evidence for sim.3ue.co widget HTTP 429s."""
    reader = getattr(tab, "network_responses_since", None)
    if not callable(reader):
        return None
    rows = reader(
        cursor,
        host="sim.3ue.co",
        path_contains="/widgetApi/",
        status=429,
    )
    if not isinstance(rows, list) or not rows:
        return None
    responses = []
    for row in rows[:25]:
        split = urllib.parse.urlsplit(str(row.get("url") or ""))
        responses.append(
            {
                "source_host": str(split.hostname or "").casefold(),
                "path": split.path[:1000],
                "query_keys": sorted(urllib.parse.parse_qs(split.query)),
                "status": row.get("status"),
                "status_text": str(row.get("status_text") or "")[:200],
                "resource_type": str(row.get("resource_type") or "")[:100],
                "protocol": str(row.get("protocol") or "")[:100],
            }
        )
    return {
        "schema_version": 1,
        "status": "captured",
        "classification": "mirror_widget_http_429",
        "response_count": len(rows),
        "responses": responses,
        "responses_truncated": len(rows) > len(responses),
        "captured_at_asia_shanghai": datetime.now(
            ZoneInfo("Asia/Shanghai")
        ).isoformat(),
    }


def raise_for_mirror_widget_rate_limit(tab, cursor: int, phase: str) -> None:
    evidence = mirror_widget_rate_limit_evidence(tab, cursor)
    if evidence:
        raise MirrorUpstreamRateLimited(
            f"mirror widget API returned HTTP 429 during {phase}",
            diagnostic={**evidence, "phase": phase},
        )


def visible_website_suggestion_texts(tab) -> list[str]:
    """Visible Quick Search website row labels, lowercased."""
    result = tab.js(
        (
            "(()=>{const sections=[...document.querySelectorAll("
            "'[data-automation=\"quick-search-tab-all-websites\"]')];"
            "const rows=sections.flatMap(section=>"
            "[...section.querySelectorAll('[data-automation-type=\"website\"]')]"
            ".map(icon=>icon.parentElement).filter(Boolean));"
            "return [...new Set(rows)]"
            ".map(row=>(row.innerText||'').trim().toLowerCase())"
            ".filter(Boolean)})()"
        ),
        timeout=20,
    )
    if not isinstance(result, list):
        return []
    return [str(item).strip().lower() for item in result if str(item).strip()]


def stale_wrong_website_suggestions(tab, domain: str) -> bool:
    """True when overlay website rows exist but none match the target domain.

    Empty overlay can still be an in-flight query. Wrong leftover sites from
    the previous report are not.
    """
    wanted = str(domain or "").strip().lower()
    if not wanted:
        return False
    texts = visible_website_suggestion_texts(tab)
    return bool(texts) and all(text != wanted for text in texts)


def exact_website_row_count(tab, domain: str) -> int:
    """Count exact website suggestions, excluding the current-site query bar chip."""
    exact = _js_string(domain)
    result = tab.js(
        (
            "(()=>{const wanted=%s;"
            "const sections=[...document.querySelectorAll("
            "'[data-automation=\"quick-search-tab-all-websites\"]')];"
            "const rows=sections.flatMap(section=>"
            "[...section.querySelectorAll('[data-automation-type=\"website\"]')]"
            ".map(icon=>icon.parentElement).filter(Boolean));"
            "return [...new Set(rows)]"
            ".filter(row=>(row.innerText||'').trim().toLowerCase()===wanted).length})()"
        )
        % exact,
        timeout=20,
    )
    return result if isinstance(result, int) and not isinstance(result, bool) else 0


def click_exact_website_row(tab, domain: str) -> bool:
    """Click the one exact website suggestion returned by Quick Search."""
    exact = _js_string(domain)
    return bool(
        tab.js(
            (
                "(()=>{const wanted=%s;"
                "const sections=[...document.querySelectorAll("
                "'[data-automation=\"quick-search-tab-all-websites\"]')];"
                "const rows=sections.flatMap(section=>"
                "[...section.querySelectorAll('[data-automation-type=\"website\"]')]"
                ".map(icon=>icon.parentElement).filter(Boolean));"
                "const exact=[...new Set(rows)]"
                ".filter(row=>(row.innerText||'').trim().toLowerCase()===wanted);"
                "if(exact.length!==1)return false;exact[0].click();return true})()"
            )
            % exact,
            timeout=20,
        )
    )


def quick_search_diagnostic(
    tab,
    domain: str,
    phase: str,
    timeout_seconds: float | None = None,
) -> dict:
    """Capture bounded Quick Search identity evidence without changing page state."""
    placeholder = _js_string(QUICK_SEARCH_PLACEHOLDER)
    captured_at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    try:
        state = tab.js(
            (
                "(()=>{const p=%s;"
                "const input=[...document.querySelectorAll('input')]"
                ".find(e=>e.placeholder===p);"
                "const visible=e=>!!(e&&(e.offsetWidth||e.offsetHeight||"
                "e.getClientRects().length));"
                "const sections=[...document.querySelectorAll("
                "'[data-automation=\"quick-search-tab-all-websites\"]')];"
                "const icons=sections.flatMap(section=>"
                "[...section.querySelectorAll('[data-automation-type=\"website\"]')]);"
                "const rows=[...new Set(icons.map(icon=>icon.parentElement)"
                ".filter(Boolean))];"
                "const candidates=rows.map(row=>{"
                "const link=row.matches('a')?row:row.querySelector('a');"
                "return {text:(row.innerText||'').replace(/\\s+/g,' ').trim().slice(0,300),"
                "href:link&&link.href?link.href:null}});"
                "const types={};"
                "for(const node of document.querySelectorAll('[data-automation-type]')){"
                "const kind=node.getAttribute('data-automation-type')||'unknown';"
                "types[kind]=(types[kind]||0)+1}"
                "return {current_url:location.href,document_title:document.title,"
                "observed_input_value:input?input.value:null,input_visible:visible(input),"
                "website_section_count:sections.length,website_candidates:candidates.slice(0,25),"
                "website_candidates_total:candidates.length,"
                "website_candidates_truncated:candidates.length>25,"
                "result_type_counts:types,"
                "busy_marker_count:document.querySelectorAll("
                "'[aria-busy=\"true\"],[role=\"progressbar\"]').length}})()"
            )
            % placeholder,
            timeout=30,
        )
    except Exception as error:  # diagnostic failure must not hide the selection failure
        return {
            "schema_version": 1,
            "status": "diagnostic_unavailable",
            "phase": phase,
            "expected_domain": domain,
            "timeout_seconds": timeout_seconds,
            "diagnostic_error_type": type(error).__name__,
            "diagnostic_error": str(error)[:500],
            "captured_at_asia_shanghai": captured_at,
        }

    if not isinstance(state, dict):
        state = {}
    raw_candidates = state.get("website_candidates")
    if not isinstance(raw_candidates, list):
        raw_candidates = []
    candidates = []
    for row in raw_candidates:
        if not isinstance(row, dict):
            continue
        candidates.append(
            {
                "text": str(row.get("text") or "")[:300],
                "href": str(row.get("href"))[:1000] if row.get("href") else None,
            }
        )
    exact_count = sum(
        1
        for row in candidates
        if row["text"].strip().casefold() == domain.casefold()
    )
    type_counts = state.get("result_type_counts")
    if not isinstance(type_counts, dict):
        type_counts = {}
    def safe_count(value: object) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    total_candidates = safe_count(state.get("website_candidates_total"))
    if total_candidates < len(candidates):
        total_candidates = len(candidates)
    return {
        "schema_version": 1,
        "status": "captured",
        "phase": phase,
        "expected_domain": domain,
        "timeout_seconds": timeout_seconds,
        "current_url": str(state.get("current_url") or "")[:2000],
        "document_title": str(state.get("document_title") or "")[:500],
        "observed_input_value": (
            str(state.get("observed_input_value"))[:500]
            if state.get("observed_input_value") is not None
            else None
        ),
        "input_visible": bool(state.get("input_visible")),
        "website_section_count": safe_count(state.get("website_section_count")),
        "website_candidate_count": total_candidates,
        "website_candidates": candidates,
        "website_candidates_truncated": bool(
            state.get("website_candidates_truncated")
        ),
        "exact_website_candidate_count": exact_count,
        "result_type_counts": {
            str(key)[:100]: int(value)
            for key, value in type_counts.items()
            if isinstance(value, int) and not isinstance(value, bool)
        },
        "busy_marker_count": safe_count(state.get("busy_marker_count")),
        "captured_at_asia_shanghai": captured_at,
    }


def reload_exact_route_if_body_stale(tab, state: object, domain: str) -> bool:
    """Reload once when Quick Search changed the hash but the SPA kept the old site body."""
    if not isinstance(state, dict):
        return False
    url = str(state.get("url") or "")
    text = str(state.get("text") or "")
    if not url_matches_source(url, MIRROR_BASE_URL):
        return False
    if hash_route_query_params(url).get("key", []) != [domain]:
        return False
    if selected_website_report_ready(url, text, domain):
        return False
    response = tab.send("Page.reload", {"ignoreCache": False}, timeout=20)
    if response.get("error"):
        raise MirrorUiError(f"mirror stale report reload failed: {response['error']}")
    time.sleep(3)
    return True


def is_website_keywords_route(url: object) -> bool:
    return (
        url_matches_source(url, MIRROR_BASE_URL)
        and "website-keyword" in hash_route_path(url).casefold()
    )


def forbidden_findword_capture_url(url: object) -> bool:
    """True for report pages that must not be saved as Website Keywords coverage."""
    text = str(url or "").casefold()
    if any(token in text for token in FINDWORD_FORBIDDEN_CAPTURE_TOKENS):
        return True
    path = hash_route_path(url).casefold()
    if "website-keyword" in path:
        return False
    if "websiteanalysis/home" in path:
        return True
    return path.rstrip("/").endswith("/home") and "organicsearch" in path


def website_keywords_capture_url(url: object, host: str) -> bool:
    if forbidden_findword_capture_url(url):
        return False
    if not current_key_is_bound(url, host):
        return False
    return "website-keyword" in hash_route_path(url).casefold()


def website_keywords_search_type(host: str) -> str:
    """Root host → domain; help.bfl.ai / blog-platform hosts → subdomain."""
    host = str(host or "").strip().lower().rstrip(".")
    return "subdomain" if host.count(".") >= 2 else "domain"


def website_keywords_page_filter(host: str) -> str:
    host = str(host or "").strip().lower()
    return json.dumps(
        [{"url": host, "searchType": website_keywords_search_type(host)}],
        separators=(",", ":"),
    )


def website_keywords_hash_for_host(host: str) -> str:
    host = str(host or "").strip().lower()
    query = urllib.parse.urlencode(
        {
            "key": host,
            "webSource": "Total",
            "IncludeNoneBranded": "true",
            "selectedPageTab": "Organic",
            "pageFilter": website_keywords_page_filter(host),
        }
    )
    return f"{MIRROR_BASE_URL}/#{WEBSITE_KEYWORDS_HASH_PATH}?{query}"


def rewrite_website_keywords_hash_key(url: object, host: str) -> str:
    """Same Website Keywords report: switch host on this hash. Do not load a new document."""
    host = str(host or "").strip().lower()
    if not host or "/" in host or " " in host:
        raise MirrorUiError(f"invalid website domain: {host!r}")
    if not is_website_keywords_route(url):
        raise MirrorUiError("hash key switch requires an open Website Keywords report")
    parsed = urllib.parse.urlsplit(str(url))
    frag = urllib.parse.urlsplit(parsed.fragment)
    query = urllib.parse.parse_qs(frag.query, keep_blank_values=True)
    query["key"] = [host]
    query["IncludeNoneBranded"] = ["true"]
    query["selectedPageTab"] = ["Organic"]
    if not query.get("webSource"):
        query["webSource"] = ["Total"]
    query["pageFilter"] = [website_keywords_page_filter(host)]
    new_query = urllib.parse.urlencode(query, doseq=True)
    new_frag = frag.path + (("?" + new_query) if new_query else "")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.query, new_frag)
    )


def apply_location_hash(tab, url: str) -> str:
    fragment = urllib.parse.urlsplit(str(url)).fragment
    hashed = "#" + str(fragment).lstrip("#")
    result = tab.js(
        "(()=>{location.hash=%s;return location.href})()" % _js_string(hashed),
        timeout=20,
    )
    return str(result or "")


def _body_has_host(text: object, host: str) -> bool:
    wanted = str(host or "").strip().lower()
    return bool(wanted) and wanted in str(text or "").casefold()


KEYWORD_TABLE_READY_RE = re.compile(
    r"(关键词|Keyword|Search Terms?)\s*\([\d,]+\)|似乎没有足够的数据"
)
EMPTY_TABLE_SENTENCE_RE = re.compile(r"似乎没有足够的数据")


def website_keywords_host_chip(text: object, host: str) -> bool:
    """True when the site chip is this host, not a longer host that contains it."""
    wanted = str(host or "").strip().lower()
    if not wanted:
        return False
    for line in str(text or "").splitlines():
        token = line.strip().casefold()
        if token == wanted or token in {wanted + " 域", wanted + " 子域名"}:
            return True
    return False


def website_keywords_empty_table(text: object, host: str) -> bool:
    """Bound empty WK table: this host's chip plus the empty-table sentence."""
    return website_keywords_host_chip(text, host) and bool(
        EMPTY_TABLE_SENTENCE_RE.search(str(text or ""))
    )


def _website_keywords_body_ready(text: object, host: str) -> bool:
    """Chip text is not enough; wait for the keyword table or typed no_data."""
    return website_keywords_host_chip(text, host) and bool(
        KEYWORD_TABLE_READY_RE.search(str(text or ""))
    )


def wait_website_keywords_bound(tab, host: str, timeout: float) -> dict:
    deadline = time.time() + max(float(timeout), 0)
    last = {"url": "", "text": "", "title": ""}
    while True:
        last = read_mirror_report_state(tab)
        url = last.get("url") or ""
        if website_keywords_capture_url(url, host) and _website_keywords_body_ready(
            last.get("text"), host
        ):
            return last
        if time.time() >= deadline:
            break
        time.sleep(0.5)
    raise MirrorUiError(
        f"Website Keywords did not bind key={host} in the report body",
        diagnostic={
            "phase": "website_keywords_hash_bind",
            "expected_domain": host,
            "current_url": str(last.get("url") or "")[:2000],
        },
    )


def click_website_keywords_site_chip(tab, domain: str) -> bool:
    wanted = str(domain or "").strip().lower()
    if not wanted:
        return False
    label = "子域名" if website_keywords_search_type(wanted) == "subdomain" else "域"
    return bool(
        tab.js(
            (
                "(()=>{const wanted=%s;const label=%s;"
                "const visible=e=>!!(e&&(e.offsetWidth||e.offsetHeight||"
                "e.getClientRects().length));"
                "const hits=[...document.querySelectorAll("
                "'[data-automation=\"list-item-website\"]')].filter(visible)"
                ".filter(e=>{"
                "const t=(e.innerText||'').replace(/\\s+/g,' ').trim().toLowerCase();"
                "return t===wanted+' '+label;});"
                "if(hits.length!==1)return false;hits[0].click();return true})()"
            )
            % (_js_string(wanted), _js_string(label)),
            timeout=20,
        )
    )


def click_organic_website_keywords_cta(tab, host: str) -> bool:
    """Click unique '查看更多搜索词' only when href is WK + key=host."""
    host = str(host or "").strip().lower()
    if not host:
        return False
    result = tab.js(
        (
            "(()=>{const host=%s;"
            "const visible=e=>!!(e&&(e.offsetWidth||e.offsetHeight||e.getClientRects().length));"
            "const nodes=[...document.querySelectorAll('a')].filter(a=>{"
            "if(!visible(a))return false;"
            "const href=(a.getAttribute('href')||'').toLowerCase();"
            "const text=(a.innerText||'').replace(/\\s+/g,' ').trim();"
            "return text==='查看更多搜索词' && href.includes('website-keyword-v2')"
            " && href.includes('key='+host);});"
            "if(nodes.length!==1)return {ok:false,n:nodes.length};"
            "nodes[0].click();return {ok:true}})()"
        )
        % _js_string(host),
        timeout=20,
    )
    return isinstance(result, dict) and bool(result.get("ok"))


def bind_website_keywords_host(tab, domain: str, timeout: float = 180.0) -> dict:
    """Stay on Website Keywords. Prefer hash key=; Quick Search is last resort."""
    domain = str(domain or "").strip().lower()
    if not domain or "/" in domain or " " in domain:
        raise MirrorUiError(f"invalid website domain: {domain!r}")
    require_mirror_tab(tab)
    state = read_mirror_report_state(tab)
    url = state.get("url") or ""
    if website_keywords_capture_url(url, domain) and _website_keywords_body_ready(
        state.get("text"), domain
    ):
        return _selection_result(domain, url, "already_bound")

    hash_timeout = min(float(timeout), 45.0)
    if is_website_keywords_route(url):
        apply_location_hash(tab, rewrite_website_keywords_hash_key(url, domain))
        try:
            bound = wait_website_keywords_bound(tab, domain, hash_timeout)
            return _selection_result(domain, bound.get("url"), "hash_key")
        except MirrorUiError:
            if click_website_keywords_site_chip(tab, domain):
                bound = wait_website_keywords_bound(tab, domain, hash_timeout)
                return _selection_result(domain, bound.get("url"), "site_chip")
    elif current_key_is_bound(url, domain):
        apply_location_hash(tab, website_keywords_hash_for_host(domain))
        bound = wait_website_keywords_bound(tab, domain, timeout)
        return _selection_result(domain, bound.get("url"), "hash_from_bound_key")

    _quick_search_click_exact_website(tab, domain, timeout)
    hashed = False
    cta_tried = False
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = read_mirror_report_state(tab)
        url = state.get("url") or ""
        if website_keywords_capture_url(url, domain) and _website_keywords_body_ready(
            state.get("text"), domain
        ):
            return _selection_result(
                domain, url, "quick_search_then_website_keywords"
            )
        if current_key_is_bound(url, domain) and not hashed:
            if not is_website_keywords_route(url):
                apply_location_hash(tab, website_keywords_hash_for_host(domain))
            hashed = True
            continue
        if (
            current_key_is_bound(url, domain)
            and hashed
            and not is_website_keywords_route(url)
            and not cta_tried
        ):
            cta_tried = True
            click_organic_website_keywords_cta(tab, domain)
            continue
        time.sleep(0.5)
    raise MirrorUiError(
        f"Website Keywords did not bind key={domain} after Quick Search",
        diagnostic={
            "phase": "quick_search_then_website_keywords",
            "expected_domain": domain,
        },
    )


def _quick_search_click_exact_website(tab, domain: str, timeout: float) -> int:
    """Open header Quick Search and click the exact website row. Does not wait for report ready."""
    cursor_reader = getattr(tab, "network_response_cursor", None)
    network_cursor = cursor_reader() if callable(cursor_reader) else 0

    if not open_header_quick_search(tab):
        raise MirrorUiError("mirror Quick Search control was not found")

    deadline = time.time() + min(timeout, 12)
    while time.time() < deadline:
        ready = website_suggestion_section_present(tab) or bool(
            tab.js(
                (
                    "(()=>{%sreturn !!(e&&(e.offsetWidth||e.offsetHeight||"
                    "e.getClientRects().length))})()"
                )
                % _quick_search_input_js(_js_string(QUICK_SEARCH_PLACEHOLDER)),
                timeout=20,
            )
        )
        if ready:
            break
        if not website_suggestion_section_present(tab):
            open_header_quick_search(tab)
        time.sleep(0.5)
    else:
        raise MirrorUiError("mirror Quick Search input did not become visible")

    starting_value = read_quick_search_value(tab)
    preserve_or_replace_quick_search_value(tab, domain)
    preserved_identical_query = starting_value == domain
    restarted_stale_identical_query = False
    wait_started = time.time()

    deadline = time.time() + timeout
    while time.time() < deadline:
        result_count = exact_website_row_count(tab, domain)
        raise_for_mirror_widget_rate_limit(
            tab,
            network_cursor,
            "quick_search_exact_website_wait",
        )
        if result_count == 1:
            break
        if isinstance(result_count, int) and result_count > 1:
            raise MirrorUiError(
                f"mirror Quick Search returned {result_count} exact website rows",
                diagnostic=quick_search_diagnostic(
                    tab,
                    domain,
                    "multiple_exact_website_rows",
                    timeout,
                ),
            )
        if (
            not restarted_stale_identical_query
            and result_count == 0
            and time.time() - wait_started >= STALE_IDENTICAL_QUERY_RESTART_SECONDS
            and (
                preserved_identical_query
                or stale_wrong_website_suggestions(tab, domain)
            )
        ):
            # Leftover identical input, or overlay still listing the previous
            # sites, is not an in-flight query for this domain. Retype once.
            replace_quick_search_value(tab, domain)
            restarted_stale_identical_query = True
        time.sleep(1)
    else:
        raise MirrorExactWebsiteNotFound(
            f"mirror Quick Search returned no exact website row for {domain}",
            diagnostic=quick_search_diagnostic(
                tab,
                domain,
                "exact_website_row_absent_after_timeout",
                timeout,
            ),
        )

    clicked = click_exact_website_row(tab, domain)
    if not clicked:
        raise MirrorUiError(
            f"mirror exact website row could not be clicked for {domain}",
            diagnostic=quick_search_diagnostic(
                tab,
                domain,
                "exact_website_row_click_failed",
                timeout,
            ),
        )
    return network_cursor


def select_exact_website(tab, domain: str, timeout: float = 180.0) -> dict:
    """Use Quick Search -> exact website result -> click on the authorized mirror tab."""
    domain = str(domain or "").strip().lower()
    if not domain or "/" in domain or " " in domain:
        raise MirrorUiError(f"invalid website domain: {domain!r}")
    require_mirror_tab(tab)
    already = tab.js(
        """(()=>({url:location.href,text:document.body?document.body.innerText:''}))()""",
        timeout=30,
    )
    if isinstance(already, dict) and selected_website_report_ready(
        already.get("url"), already.get("text"), domain
    ):
        return _selection_result(domain, already.get("url"), "already_bound")

    network_cursor = _quick_search_click_exact_website(tab, domain, timeout)
    deadline = time.time() + timeout
    exact_route_seen_at = None
    stale_route_reloaded = False
    while time.time() < deadline:
        state = tab.js(
            """(()=>({url:location.href,text:document.body?document.body.innerText:''}))()""",
            timeout=30,
        )
        raise_for_mirror_widget_rate_limit(
            tab,
            network_cursor,
            "selected_report_binding",
        )
        if isinstance(state, dict):
            url = state.get("url", "")
            text = state.get("text", "")
            key = hash_route_query_params(url).get("key", [])
            if selected_website_report_ready(url, text, domain):
                return _selection_result(
                    domain, url, "quick_search_exact_website_click"
                )
            if url_matches_source(url, MIRROR_BASE_URL) and key == [domain]:
                if exact_route_seen_at is None:
                    exact_route_seen_at = time.time()
                elif (
                    not stale_route_reloaded
                    and time.time() - exact_route_seen_at >= min(8.0, timeout / 3)
                ):
                    stale_route_reloaded = reload_exact_route_if_body_stale(
                        tab,
                        state,
                        domain,
                    )
                    if stale_route_reloaded:
                        continue
            else:
                exact_route_seen_at = None
        time.sleep(1)
    raise MirrorUiError(
        f"mirror did not bind the report body and URL to {domain}",
        diagnostic=quick_search_diagnostic(
            tab,
            domain,
            "report_body_and_url_binding_failed",
            timeout,
        ),
    )


def current_key_is_bound(url: object, domain: str) -> bool:
    return (
        url_matches_source(url, MIRROR_BASE_URL)
        and hash_route_query_params(url).get("key", []) == [domain]
    )


def sidebar_href_key(href: object) -> str | None:
    """Exact `key=` on a sidebar hash href. Subdomain keys are not the root."""
    identity = sidebar_href_identity(href)
    if not identity:
        return None
    if identity.startswith("#"):
        synthetic = f"{MIRROR_BASE_URL}/{identity}"
    else:
        synthetic = str(identity)
    keys = hash_route_query_params(synthetic).get("key") or []
    if len(keys) != 1:
        return None
    key = str(keys[0]).strip().lower()
    return key or None


def sidebar_href_conflicts_with_domain(href: object, domain: str) -> bool:
    key = sidebar_href_key(href)
    wanted = str(domain or "").strip().lower()
    return key is not None and wanted != "" and key != wanted


def website_report_bind_status(
    url: object,
    domain: str,
    report_name: str = "search_overview",
) -> str:
    """bound only when host, report route, and exact key=domain all match."""
    if report_name not in MIRROR_SIDEBAR_REPORTS:
        return "unbound"
    if report_url_is_target(url, report_name, domain):
        return "bound"
    return "unbound"


def report_url_is_target(url: object, report_name: str, domain: str) -> bool:
    spec = MIRROR_SIDEBAR_REPORTS[report_name]
    if not current_key_is_bound(url, domain):
        return False
    path = hash_route_path(url).casefold()
    return any(token in path for token in spec["route_tokens"])


def sidebar_href_identity(href: object) -> str | None:
    """Prefer the raw hash route; node.href may resolve against pro.similarweb.com."""
    text = str(href or "").strip()
    if not text:
        return None
    if text.startswith("#") or text.lower().startswith("javascript:"):
        return text
    parsed = urllib.parse.urlsplit(text)
    host = (parsed.hostname or "").casefold()
    if (
        host in {"sim.3ue.co", "pro.similarweb.com"}
        and parsed.fragment.startswith("/digitalsuite/websiteanalysis/")
    ):
        return "#" + parsed.fragment
    return text


def candidate_stays_on_mirror(href: object) -> bool:
    """Allow same-tab hash routes, including official-host templates used by the mirror SPA."""
    text = str(href or "").strip()
    if not text or text.startswith("#") or text.lower().startswith("javascript:"):
        return True
    identity = sidebar_href_identity(text)
    if identity and identity.startswith("#/digitalsuite/websiteanalysis/"):
        return True
    return url_matches_source(text, MIRROR_BASE_URL)


def choose_sidebar_candidate(
    candidates: object,
    labels: tuple[str, ...] | list[str],
    route_tokens: tuple[str, ...] | list[str],
) -> dict | None:
    """Pick the one exact visible sidebar control; never fall back to a fuzzy row."""
    wanted = {str(label) for label in labels}
    tokens = tuple(str(token).casefold() for token in route_tokens)
    exact: list[dict] = []
    rows = candidates if isinstance(candidates, list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if text not in wanted:
            continue
        href = row.get("href")
        href_text = str(href)[:1000] if href else None
        if not candidate_stays_on_mirror(href_text):
            continue
        identity = sidebar_href_identity(href_text) if href_text else None
        if identity and identity.startswith("#"):
            href_text = identity[:1000]
        exact.append(
            {
                "text": text,
                "href": href_text,
                "tag": str(row.get("tag") or "")[:40],
                "role": str(row.get("role") or "")[:40] or None,
            }
        )
    if len(exact) == 1:
        return exact[0]
    href_bound = [
        row
        for row in exact
        if any(token in str(row.get("href") or "").casefold() for token in tokens)
    ]
    if len(href_bound) == 1:
        return href_bound[0]
    return None


def list_visible_sidebar_candidates(tab, labels: tuple[str, ...] | list[str]) -> list[dict]:
    """Read visible exact-label sidebar controls without changing page state."""
    result = tab.js(
        (
            "(()=>{const labels=new Set(%s);"
            "const visible=e=>!!(e&&(e.offsetWidth||e.offsetHeight||"
            "e.getClientRects().length));"
            "const norm=s=>(s||'').replace(/\\s+/g,' ').trim();"
            "const items=[];"
            "for(const node of document.querySelectorAll(%s)){"
            "if(!visible(node))continue;"
            "const text=norm(node.innerText);"
            "if(!labels.has(text))continue;"
            "const hrefAttr=node.getAttribute('href')||'';"
            "const href=hrefAttr||node.href||'';"
            "items.push({text:text,href:href?String(href).slice(0,1000):null,"
            "tag:node.tagName.toLowerCase(),"
            "role:node.getAttribute('role')||null})}"
            "return items.slice(0,20)})()"
        )
        % (
            json.dumps(list(labels), ensure_ascii=False),
            _js_string(SIDEBAR_CLICKABLE_SELECTOR),
        ),
        timeout=20,
    )
    if not isinstance(result, list):
        return []
    candidates = []
    for row in result:
        if not isinstance(row, dict):
            continue
        href = row.get("href")
        candidates.append(
            {
                "text": str(row.get("text") or "")[:80],
                "href": str(href)[:1000] if href else None,
                "tag": str(row.get("tag") or "")[:40],
                "role": str(row.get("role") or "")[:40] or None,
            }
        )
    return candidates


def click_sidebar_candidate(tab, candidate: dict) -> bool:
    """Click the already-uniquified visible sidebar control once."""
    wanted_href = candidate.get("href")
    wanted_identities = []
    if wanted_href is None:
        wanted_identities = [None]
    else:
        identity = sidebar_href_identity(wanted_href)
        wanted_identities = [wanted_href]
        if identity and identity not in wanted_identities:
            wanted_identities.append(identity)
    return bool(
        tab.js(
            (
                "(()=>{const wantedText=%s;const wantedHrefs=%s;"
                "const visible=e=>!!(e&&(e.offsetWidth||e.offsetHeight||"
                "e.getClientRects().length));"
                "const norm=s=>(s||'').replace(/\\s+/g,' ').trim();"
                "const ident=h=>{"
                "if(!h)return null;"
                "if(h.startsWith('#')||h.toLowerCase().startsWith('javascript:'))return h;"
                "try{const u=new URL(h,location.href);"
                "if((u.hostname==='sim.3ue.co'||u.hostname==='pro.similarweb.com')"
                "&&u.hash.startsWith('#/digitalsuite/websiteanalysis/'))return u.hash;}"
                "catch(err){}"
                "return h};"
                "const matches=[];"
                "for(const node of document.querySelectorAll(%s)){"
                "if(!visible(node))continue;"
                "if(norm(node.innerText)!==wantedText)continue;"
                "const hrefAttr=node.getAttribute('href')||'';"
                "const hrefProp=node.href||'';"
                "const identities=[ident(hrefAttr),ident(hrefProp)];"
                "if(wantedHrefs.length===1&&wantedHrefs[0]===null){"
                "if(hrefAttr||hrefProp)continue"
                "}else if(!wantedHrefs.some(w=>identities.includes(w)||identities.includes(ident(w)))){"
                "continue}"
                "matches.push(node)}"
                "if(matches.length!==1)return false;matches[0].click();"
                "return true})()"
            )
            % (
                _js_string(candidate.get("text") or ""),
                json.dumps(wanted_identities, ensure_ascii=False),
                _js_string(SIDEBAR_CLICKABLE_SELECTOR),
            ),
            timeout=20,
        )
    )


def read_mirror_report_state(tab) -> dict:
    state = tab.js(
        "(()=>({url:location.href,text:document.body?document.body.innerText:'',"
        "title:document.title}))()",
        timeout=30,
    )
    if not isinstance(state, dict):
        return {"url": "", "text": "", "title": ""}
    return {
        "url": str(state.get("url") or ""),
        "text": str(state.get("text") or ""),
        "title": str(state.get("title") or ""),
    }


def sidebar_navigation_diagnostic(
    tab,
    domain: str,
    report_name: str,
    phase: str,
    timeout_seconds: float | None = None,
    candidates: list[dict] | None = None,
    chosen: dict | None = None,
    clicked: bool | None = None,
) -> dict:
    """Capture bounded sidebar identity evidence without inventing a data status."""
    captured_at = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    try:
        state = read_mirror_report_state(tab)
    except Exception as error:  # diagnostic failure must not hide the navigation failure
        return {
            "schema_version": 1,
            "status": "diagnostic_unavailable",
            "phase": phase,
            "expected_domain": domain,
            "expected_report": report_name,
            "timeout_seconds": timeout_seconds,
            "clicked": clicked,
            "diagnostic_error_type": type(error).__name__,
            "diagnostic_error": str(error)[:500],
            "captured_at_asia_shanghai": captured_at,
        }
    url = state["url"]
    keys = hash_route_query_params(url).get("key") or []
    return {
        "schema_version": 1,
        "status": "captured",
        "phase": phase,
        "expected_domain": domain,
        "expected_report": report_name,
        "timeout_seconds": timeout_seconds,
        "current_url": url[:2000],
        "document_title": state["title"][:500],
        "current_key": keys[0] if len(keys) == 1 else None,
        "current_route_path": hash_route_path(url)[:500],
        "target_route_bound": (
            report_url_is_target(url, report_name, domain)
            if report_name in MIRROR_SIDEBAR_REPORTS
            else False
        ),
        "candidates": candidates or [],
        "candidate_count": len(candidates or []),
        "chosen": chosen,
        "clicked": clicked,
        "body_contains_domain": domain.casefold() in state["text"].casefold(),
        "captured_at_asia_shanghai": captured_at,
    }


def navigate_mirror_report_via_sidebar(
    tab,
    report_name: str,
    domain: str,
    timeout: float = 90.0,
) -> dict:
    """Click one visible sidebar report once; never hash-navigate or call data APIs."""
    domain = str(domain or "").strip().lower()
    if not domain or "/" in domain or " " in domain:
        raise MirrorUiError(f"invalid website domain: {domain!r}")
    if report_name not in MIRROR_SIDEBAR_REPORTS:
        raise MirrorUiError(f"unsupported mirror sidebar report: {report_name!r}")
    spec = MIRROR_SIDEBAR_REPORTS[report_name]
    require_mirror_tab(tab)
    cursor_reader = getattr(tab, "network_response_cursor", None)
    network_cursor = cursor_reader() if callable(cursor_reader) else 0

    state = read_mirror_report_state(tab)
    if not current_key_is_bound(state["url"], domain):
        raise MirrorSidebarNavigationError(
            f"mirror sidebar navigation requires key={domain} before clicking {report_name}",
            diagnostic=sidebar_navigation_diagnostic(
                tab,
                domain,
                report_name,
                "current_key_not_bound",
                timeout,
                clicked=False,
            ),
        )

    already_on_target = report_url_is_target(state["url"], report_name, domain)
    clicked = False
    chosen = None
    candidates: list[dict] = []
    if not already_on_target:
        candidates = list_visible_sidebar_candidates(tab, spec["labels"])
        chosen = choose_sidebar_candidate(
            candidates,
            spec["labels"],
            spec["route_tokens"],
        )
        if chosen is None:
            raise MirrorSidebarNavigationError(
                f"mirror sidebar has no unique {report_name} control",
                diagnostic=sidebar_navigation_diagnostic(
                    tab,
                    domain,
                    report_name,
                    "unique_sidebar_target_absent",
                    timeout,
                    candidates=candidates,
                    clicked=False,
                ),
            )
        if sidebar_href_conflicts_with_domain(chosen.get("href"), domain):
            raise MirrorSidebarNavigationError(
                f"mirror sidebar {report_name} href key is not {domain}",
                diagnostic=sidebar_navigation_diagnostic(
                    tab,
                    domain,
                    report_name,
                    "sidebar_href_stale_key",
                    timeout,
                    candidates=candidates,
                    chosen=chosen,
                    clicked=False,
                ),
            )
        if not click_sidebar_candidate(tab, chosen):
            raise MirrorSidebarNavigationError(
                f"mirror sidebar {report_name} control could not be clicked",
                diagnostic=sidebar_navigation_diagnostic(
                    tab,
                    domain,
                    report_name,
                    "sidebar_click_failed",
                    timeout,
                    candidates=candidates,
                    chosen=chosen,
                    clicked=False,
                ),
            )
        clicked = True

    deadline = time.time() + timeout
    while time.time() < deadline:
        raise_for_mirror_widget_rate_limit(
            tab,
            network_cursor,
            f"sidebar_{report_name}",
        )
        state = read_mirror_report_state(tab)
        if (
            report_url_is_target(state["url"], report_name, domain)
            and domain.casefold() in state["text"].casefold()
        ):
            return {
                "status": "navigated",
                "domain": domain,
                "report": report_name,
                "final_url": state["url"],
                "clicked": clicked,
                "navigation_mode": "mirror_sidebar_click",
                "chosen": chosen,
                "navigated_at_asia_shanghai": datetime.now(
                    ZoneInfo("Asia/Shanghai")
                ).isoformat(),
            }
        time.sleep(1)
    raise MirrorSidebarNavigationError(
        f"mirror sidebar did not bind {report_name} to {domain}",
        diagnostic=sidebar_navigation_diagnostic(
            tab,
            domain,
            report_name,
            (
                "route_or_body_unbound_after_click"
                if clicked
                else "route_or_body_unbound_without_click"
            ),
            timeout,
            candidates=candidates,
            chosen=chosen,
            clicked=clicked,
        ),
    )


def interpret_dashboard_quota_percent(
    displayed_percent: float | None,
    *,
    explicit_exhaustion: bool,
) -> dict:
    """Map a Dashboard percent to used/available semantics.

    User-defined: 「API 今日配额 0%」is used 0% and available. Other bare
    percents stay unknown. Explicit exhaustion text still wins.
    """
    if explicit_exhaustion:
        return {
            "api_quota_percent_semantics": "exhausted",
            "api_quota_used_percent": 0.0 if displayed_percent == 0 else None,
            "api_quota_available": False,
        }
    if displayed_percent == 0:
        return {
            "api_quota_percent_semantics": "used_percent",
            "api_quota_used_percent": 0.0,
            "api_quota_available": True,
        }
    return {
        "api_quota_percent_semantics": "unknown",
        "api_quota_used_percent": None,
        "api_quota_available": None,
    }


def hover_similarweb_quota_tooltip(tab) -> str | None:
    """Nebular progress bar shows used/limit only in the hover tooltip."""
    box = tab.js(
        r"""(()=>{const cards=[...document.querySelectorAll('nb-card')];
        const card=cards.find(c=>/similarweb\.svg/i.test(
          (c.querySelector('.logo')||{}).style?.backgroundImage||'')
          || /Similarweb/i.test(c.innerText||''));
        const bar=card&&card.querySelector('nb-progress-bar');
        if(!bar)return null;
        const r=bar.getBoundingClientRect();
        return {x:r.x+r.width/2,y:r.y+r.height/2};})()""",
        timeout=20,
    )
    if not isinstance(box, dict) or box.get("x") is None:
        return None
    tab.send(
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": float(box["x"]), "y": float(box["y"])},
    )
    time.sleep(1.0)
    tip = tab.js(
        r"""(()=>{const nodes=[...document.querySelectorAll(
          '.cdk-overlay-pane,nb-tooltip,[role="tooltip"]')];
        const hit=nodes.map(e=>(e.innerText||'').replace(/\s+/g,' ').trim()
          ).find(t=>/\d+\s*\/\s*\d+/.test(t));
        return hit||null;})()""",
        timeout=20,
    )
    return str(tip) if tip else None


def parse_quota_fraction(value: object) -> tuple[int | None, int | None]:
    """Parse Dashboard '10 / 10000' used/limit. Percent strings are not fractions."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    match = re.fullmatch(r"(\d+)\s*/\s*(\d+)", text)
    if not match:
        return None, None
    used, limit = int(match.group(1)), int(match.group(2))
    if limit <= 0:
        return None, None
    return used, limit


def parse_dashboard_quota(text: str) -> dict:
    """Parse the visible Similarweb subscription card: percent or used/limit."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in str(text or "").splitlines()]
    lines = [line for line in lines if line]
    try:
        start = next(i for i, line in enumerate(lines) if line.casefold() == "similarweb")
    except StopIteration:
        start = 0
    card = lines[start : start + 45]

    def after(label: str) -> str | None:
        try:
            index = card.index(label)
        except ValueError:
            return None
        return card[index + 1] if index + 1 < len(card) else None

    displayed = after("API 今日配额")
    percent_match = re.fullmatch(r"(\d+(?:\.\d+)?)%", displayed or "")
    displayed_percent = float(percent_match.group(1)) if percent_match else None
    used, limit = parse_quota_fraction(displayed)
    if used is None:
        for line in card:
            used, limit = parse_quota_fraction(line)
            if used is not None:
                if not displayed:
                    displayed = line
                break
    visible_text = "\n".join(lines)
    explicit_exhaustion = bool(
        re.search(
            r"(?:今日|当日|每日).{0,12}(?:配额|额度|限额).{0,12}(?:用完|耗尽|达到)",
            visible_text,
        )
    )
    interpreted = interpret_dashboard_quota_percent(
        displayed_percent,
        explicit_exhaustion=explicit_exhaustion,
    )
    if explicit_exhaustion:
        available = False
    elif used is not None and limit is not None:
        available = used < limit
        interpreted = {
            "api_quota_percent_semantics": "used_count",
            "api_quota_used_percent": None,
            "api_quota_available": available,
        }
    else:
        available = interpreted["api_quota_available"]
    return {
        "status": "rendered" if "API 今日配额" in card and displayed else "unrecognized",
        "enabled_at": after("启用时间"),
        "expires_at": after("到期时间"),
        "days_remaining": after("剩余天数"),
        "api_quota_displayed": displayed,
        "api_quota_displayed_percent": displayed_percent,
        "api_quota_used": used,
        "api_quota_limit": limit,
        "api_quota_percent_semantics": interpreted["api_quota_percent_semantics"],
        "api_quota_used_percent": interpreted["api_quota_used_percent"],
        "api_quota_available": available,
        "node": after("选择节点"),
        "language": after("选择语言"),
        "explicit_quota_exhaustion_marker": explicit_exhaustion,
        "automation_prohibited_notice_present": "请勿使用自动化工具访问Semrush Similarweb" in lines,
        "single_device_notice_present": "注意: 同一时间内仅限 1 台设备访问" in lines,
    }


def normalized_node_label(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def node_number(value: object) -> int | None:
    match = re.search(r"(?:节点|node)\s*(\d+)", normalized_node_label(value), re.I)
    return int(match.group(1)) if match else None


def preferred_node_label(
    current: object,
    available: list[object],
    preferred: int = 5,
) -> str | None:
    """Resolve the preferred node for initial use; failover is handled separately."""
    if node_number(current) == preferred:
        return normalized_node_label(current)
    return next(
        (
            normalized_node_label(label)
            for label in available
            if node_number(label) == preferred
        ),
        None,
    )


def next_available_node_number(
    current: object,
    available: list[object],
    attempted: set[int] | list[int] | tuple[int, ...],
    preferred: int = 5,
) -> int | None:
    """Choose an untried visible node once, preferring node 5 without cycling."""
    current_number = node_number(current)
    attempted_numbers = {
        int(value)
        for value in attempted
        if isinstance(value, int) and not isinstance(value, bool)
    }
    visible = sorted(
        {
            number
            for number in (node_number(value) for value in available)
            if number is not None
        }
    )
    ordered = ([preferred] if preferred in visible else []) + [
        number for number in visible if number != preferred
    ]
    return next(
        (
            number
            for number in ordered
            if number != current_number and number not in attempted_numbers
        ),
        None,
    )


def click_dashboard_similarweb_open(tab) -> dict:
    """Click the Similarweb card 打开 button on dash.3ue.co."""
    current_url = tab.js("location.href", timeout=20)
    host = urllib.parse.urlsplit(str(current_url or "")).hostname
    if host != DASHBOARD_HOST:
        raise MirrorUiError(f"open target is not on {DASHBOARD_HOST}: {current_url!r}")
    result = tab.js(
        r"""(()=>{const cards=[...document.querySelectorAll('nb-card')];
        const card=cards.find(c=>/similarweb\.svg/i.test(
          (c.querySelector('.logo')||{}).style?.backgroundImage||'')
          || /Similarweb/i.test(c.innerText||''));
        if(!card)return {ok:false,reason:'no-card'};
        const btn=[...card.querySelectorAll('a,button')].find(
          e=>/^\s*打开\s*$/.test((e.innerText||'').replace(/\s+/g,' ').trim()));
        if(!btn)return {ok:false,reason:'no-open'};
        btn.click();return {ok:true}})()""",
        timeout=20,
    )
    if not isinstance(result, dict) or not result.get("ok"):
        raise MirrorUiError(f"Similarweb 打开 could not be clicked: {result!r}")
    return result


def dashboard_similarweb_node_state(tab, *, open_options: bool = False) -> dict:
    """Read the Similarweb card node selector from dash.3ue.co."""
    current_url = tab.js("location.href", timeout=20)
    host = urllib.parse.urlsplit(str(current_url or "")).hostname
    if host != DASHBOARD_HOST:
        raise MirrorUiError(f"node target is not on {DASHBOARD_HOST}: {current_url!r}")
    if open_options:
        opened = tab.js(
            r"""(()=>{const cards=[...document.querySelectorAll('nb-card')];
            const card=cards.find(c=>/similarweb\.svg/i.test(
              (c.querySelector('.logo')||{}).style?.backgroundImage||''));
            const button=card&&card.querySelector('nb-select button.select-button');
            if(!button)return false;button.click();return true})()""",
            timeout=20,
        )
        if not opened:
            raise MirrorUiError("Similarweb node selector could not be opened")
        time.sleep(0.8)
    state = tab.js(
        r"""(()=>{const cards=[...document.querySelectorAll('nb-card')];
        const card=cards.find(c=>/similarweb\.svg/i.test(
          (c.querySelector('.logo')||{}).style?.backgroundImage||''));
        const button=card&&card.querySelector('nb-select button.select-button');
        const options=[...document.querySelectorAll(
          '.cdk-overlay-container nb-option')]
          .map(e=>(e.innerText||'').replace(/\s+/g,' ').trim())
          .filter(t=>/^节点\s*\d+\b/.test(t)&&/PRO\s*全球版/i.test(t));
        return {current:button?(button.innerText||'').replace(/\s+/g,' ').trim():null,
          available:[...new Set(options)]}})()""",
        timeout=20,
    )
    if not isinstance(state, dict) or not state.get("current"):
        raise MirrorUiError("Similarweb node selector state is unavailable")
    return {
        "current": normalized_node_label(state.get("current")),
        "available": [
            normalized_node_label(value)
            for value in state.get("available", [])
            if normalized_node_label(value)
        ],
    }


def select_open_dashboard_similarweb_node(tab, target: str, target_number: int) -> dict:
    clicked = tab.js(
        (
            "(()=>{const wanted=%s;const norm=s=>(s||'').replace(/\\s+/g,' ').trim();"
            "const rows=[...document.querySelectorAll(" 
            "'.cdk-overlay-container nb-option')].filter(e=>norm(e.innerText)===wanted);"
            "if(rows.length!==1)return false;rows[0].click();return true})()"
        )
        % _js_string(target),
        timeout=20,
    )
    if not clicked:
        raise MirrorUiError(
            f"Similarweb node {target_number} could not be clicked"
        )
    deadline = time.time() + 20
    after = None
    while time.time() < deadline:
        after = dashboard_similarweb_node_state(tab)
        if node_number(after["current"]) == target_number:
            return after
        time.sleep(0.5)
    raise MirrorUiError(f"Similarweb node {target_number} readback failed")


def dismiss_open_dashboard_node_options(tab) -> None:
    """Close the dashboard selector without changing the selected node."""
    for event_type in ("keyDown", "keyUp"):
        response = tab.send(
            "Input.dispatchKeyEvent",
            {"type": event_type, "key": "Escape", "code": "Escape"},
            timeout=20,
        )
        if response.get("error"):
            raise MirrorUiError(
                "Similarweb node selector could not be dismissed: "
                f"{response['error']}"
            )


def is_usable_x1_pro_global_node(value: object) -> bool:
    """A visible X1 PRO 全球版 node can keep a bound sim.3ue.co session."""
    text = normalized_node_label(value)
    folded = text.casefold()
    return (
        node_number(text) is not None
        and "x 1" in folded
        and "pro" in folded
        and "全球" in text
    )


def ensure_dashboard_similarweb_node(tab, preferred: int = 5) -> dict:
    """Prefer the operator-recommended node without making it exclusive."""
    before = dashboard_similarweb_node_state(tab)
    if node_number(before["current"]) == preferred:
        return {
            "status": "already_selected",
            "preferred_node": preferred,
            "before": before["current"],
            "after": before["current"],
            "available": before["available"],
            "changed": False,
            "changed_at_asia_shanghai": None,
        }
    if is_usable_x1_pro_global_node(before["current"]):
        return {
            "status": "already_selected",
            "preferred_node": preferred,
            "before": before["current"],
            "after": before["current"],
            "available": before["available"],
            "changed": False,
            "changed_at_asia_shanghai": None,
            "kept_bound_session_node": True,
        }
    opened = dashboard_similarweb_node_state(tab, open_options=True)
    target = preferred_node_label(
        opened["current"],
        opened["available"],
        preferred,
    )
    if target is None:
        dismiss_open_dashboard_node_options(tab)
        after = dashboard_similarweb_node_state(tab)
        if node_number(after["current"]) is None:
            raise MirrorUiError(
                "current Similarweb node is unreadable while the preferred node "
                f"{preferred} is unavailable"
            )
        return {
            "status": "preferred_unavailable_kept_current",
            "preferred_node": preferred,
            "before": before["current"],
            "after": after["current"],
            "available": opened["available"],
            "changed": False,
            "changed_at_asia_shanghai": None,
        }
    after = select_open_dashboard_similarweb_node(tab, target, preferred)
    return {
        "status": "selected",
        "preferred_node": preferred,
        "before": before["current"],
        "after": after["current"],
        "available": opened["available"],
        "changed": True,
        "changed_at_asia_shanghai": datetime.now(
            ZoneInfo("Asia/Shanghai")
        ).isoformat(),
    }


def failover_dashboard_similarweb_node(
    tab,
    attempted: set[int] | list[int] | tuple[int, ...],
    preferred: int = 5,
) -> dict:
    """Switch once to an untried visible node; callers own the retry bound."""
    before = dashboard_similarweb_node_state(tab)
    opened = dashboard_similarweb_node_state(tab, open_options=True)
    target_number = next_available_node_number(
        opened["current"],
        opened["available"],
        attempted,
        preferred,
    )
    if target_number is None:
        raise MirrorUiError("no untried Similarweb node is available")
    target = next(
        label
        for label in opened["available"]
        if node_number(label) == target_number
    )
    after = select_open_dashboard_similarweb_node(
        tab,
        target,
        target_number,
    )
    return {
        "status": "selected_failover",
        "preferred_node": preferred,
        "selected_node": target_number,
        "before": before["current"],
        "after": after["current"],
        "available": opened["available"],
        "attempted_before_switch": sorted(set(attempted)),
        "changed": True,
        "changed_at_asia_shanghai": datetime.now(
            ZoneInfo("Asia/Shanghai")
        ).isoformat(),
    }


def read_dashboard_quota(tab) -> dict:
    current_url = tab.js("location.href", timeout=20)
    host = urllib.parse.urlsplit(str(current_url or "")).hostname
    if host != DASHBOARD_HOST:
        raise MirrorUiError(f"quota target is not on {DASHBOARD_HOST}: {current_url!r}")
    body = tab.js("document.body ? document.body.innerText : ''", timeout=30) or ""
    result = parse_dashboard_quota(body)
    result.update(
        {
            "source_host": DASHBOARD_HOST,
            "url": current_url,
            "title": tab.js("document.title", timeout=20),
            "captured_at_asia_shanghai": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        }
    )
    return result
