#!/usr/bin/env python3
"""Tab-bound helpers for the paid sem.3ue.co Keyword Overview flow.

Same session discipline as sim.3ue.co: one authorized tab, serial reports,
35-55s between full queries, no extra tabs, no official-host exit.
Do not hash-navigate or open a second report in parallel.
"""

from __future__ import annotations

import json
import time
import urllib.parse

from semrush_source import keyword_from_url, normalize_keyword, url_matches_source


SEARCH_INPUT = '[data-test="searchbar_input"]'
SEARCH_SUBMIT = '[data-test="searchbar_search_submit"]'
SEARCH_PLACEHOLDER = "输入网站或关键词"


def _js_string(value: object) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _find_input_js() -> str:
    return "document.querySelector(%s)||document.querySelector(%s)" % (
        _js_string(SEARCH_INPUT),
        _js_string('input[placeholder="%s"]' % SEARCH_PLACEHOLDER),
    )


def _select_search_js() -> str:
    return (
        "(()=>{const e=%s;if(!e)return null;e.focus();"
        "try{e.setSelectionRange(0,(e.value||'').length);}catch(err){}"
        "if(typeof e.select==='function')e.select();"
        "return {value:e.value||'',start:e.selectionStart,end:e.selectionEnd};})()"
    ) % _find_input_js()


def _read_selection_js() -> str:
    return (
        "(()=>{const e=%s;if(!e)return null;"
        "return {value:e.value||'',start:e.selectionStart,end:e.selectionEnd};})()"
    ) % _find_input_js()


def _read_value_js() -> str:
    return "(()=>{const e=%s;return e?e.value:null})()" % _find_input_js()


class SemrushUiError(RuntimeError):
    pass


def current_overview_keyword(tab) -> str | None:
    url = tab.js("location.href", timeout=20)
    if not isinstance(url, str):
        return None
    return keyword_from_url(url)


def read_search_input(tab) -> str | None:
    value = tab.js(_read_value_js(), timeout=20)
    if value is None or isinstance(value, dict) and value.get("__error__"):
        return None
    return str(value)


def input_fully_selected(selected: dict) -> bool:
    before = str(selected.get("value") or "")
    return selected.get("start") == 0 and selected.get("end") == len(before)


def select_search_input(tab) -> dict | None:
    selected = tab.js(_select_search_js(), timeout=20)
    if not isinstance(selected, dict) or selected.get("__error__"):
        return None
    return selected


def select_all_with_meta(tab) -> None:
    for phase in ("rawKeyDown", "keyUp"):
        tab.send(
            "Input.dispatchKeyEvent",
            {
                "type": phase,
                "modifiers": 4,
                "key": "a",
                "code": "KeyA",
                "windowsVirtualKeyCode": 65,
                "nativeVirtualKeyCode": 65,
            },
            timeout=10,
        )


def replace_search_input(tab, keyword: str) -> str:
    selected = select_search_input(tab)
    if selected is None:
        raise SemrushUiError("SEMrush search input was not found")
    if not input_fully_selected(selected):
        time.sleep(1)
        selected = select_search_input(tab)
        if selected is None:
            raise SemrushUiError("SEMrush search input was not found")
    if not input_fully_selected(selected):
        select_all_with_meta(tab)
        selected = tab.js(_read_selection_js(), timeout=20)
        if (
            not isinstance(selected, dict)
            or selected.get("__error__")
            or not input_fully_selected(selected)
        ):
            raise SemrushUiError("SEMrush search input could not be fully selected")
    response = tab.send("Input.insertText", {"text": keyword}, timeout=20)
    if response.get("error"):
        raise SemrushUiError(f"SEMrush search typing failed: {response['error']}")
    observed = read_search_input(tab)
    if observed != keyword:
        raise SemrushUiError(
            f"SEMrush search value mismatch: expected {keyword!r}, observed {observed!r}"
        )
    return observed


def click_analyze(tab) -> None:
    clicked = tab.js(
        (
            "(()=>{const b=document.querySelector(%s)||[...document.querySelectorAll('button')]"
            ".find(el=>(el.innerText||'').trim()==='分析');"
            "if(!b)return false;b.click();return true})()"
        )
        % _js_string(SEARCH_SUBMIT),
        timeout=20,
    )
    if not clicked:
        raise SemrushUiError("SEMrush Analyze button was not found")


SEMRUSH_DB_LABELS = {
    "us": "美国",
    "uk": "英国",
    "au": "澳大利亚",
    "ca": "加拿大",
    "kr": "韩国",
    "fr": "法国",
    "es": "西班牙",
    "de": "德国",
    "it": "意大利",
    "br": "巴西",
    "jp": "日本",
    "sa": "沙特阿拉伯",
    "ir": "伊朗",
    "in": "印度",
    "th": "泰国",
    "ru": "俄罗斯",
    "pl": "波兰",
    "id": "印度尼西亚",
    "tw": "中国台湾",
    "hk": "中国香港",
}


def database_from_url(url: object) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    values = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query, keep_blank_values=True).get(
        "db", []
    )
    if len(values) != 1:
        return None
    code = str(values[0] or "").strip().casefold()
    return code or None


def ensure_semrush_database(tab, country_code: str) -> str:
    """Select the Keyword Overview country chip so English terms are not left on db=ca.

    After a home-page search the URL may bind q= before db= and before the
    country chip is in the DOM. Wait for either the wanted db= or a unique chip.
    """
    wanted = str(country_code or "us").strip().casefold() or "us"
    label = SEMRUSH_DB_LABELS.get(wanted)
    if not label:
        raise SemrushUiError(f"unsupported SEMrush database: {wanted}")
    labels_js = json.dumps(list(SEMRUSH_DB_LABELS.values()), ensure_ascii=False)
    open_js = (
        "(()=>{const labels=%s;const btns=[...document.querySelectorAll('button')].filter(e=>{"
        "const t=(e.innerText||'').trim();"
        "return e.offsetParent!==null && labels.includes(t);});"
        "if(btns.length!==1)return {ok:false,n:btns.length};"
        "btns[0].click();return {ok:true}})()"
    ) % labels_js
    clicked = False
    deadline = time.time() + 20
    last_n = None
    while time.time() < deadline:
        url = tab.js("location.href", timeout=20)
        current = database_from_url(url)
        if current == wanted:
            return "selected" if clicked else "already_selected"
        opened = tab.js(open_js, timeout=20)
        if isinstance(opened, dict) and opened.get("ok"):
            clicked = True
            break
        last_n = opened.get("n") if isinstance(opened, dict) else None
        time.sleep(0.4)
    else:
        raise SemrushUiError(
            f"SEMrush database chip for {wanted} could not be opened (n={last_n})"
        )
    time.sleep(0.8)
    picked = tab.js(
        (
            "(()=>{const wanted=%s;const rows=[...document.querySelectorAll('[role=\"option\"]')]"
            ".filter(e=>e.offsetParent!==null && (e.innerText||'').replace(/\\s+/g,' ').trim()===wanted);"
            "if(rows.length!==1)return {ok:false,n:rows.length};rows[0].click();return {ok:true}})()"
        )
        % _js_string(label),
        timeout=20,
    )
    if not (isinstance(picked, dict) and picked.get("ok")):
        raise SemrushUiError(f"SEMrush database option {label} could not be clicked")
    deadline = time.time() + 20
    while time.time() < deadline:
        current = database_from_url(tab.js("location.href", timeout=20))
        if current == wanted:
            return "selected"
        time.sleep(0.4)
    raise SemrushUiError(f"SEMrush database did not switch to {wanted}")


def wait_for_overview_keyword(tab, keyword: str, timeout: float = 25) -> str | None:
    """Wait until the Keyword Overview URL binds q= to the target keyword."""
    expected = normalize_keyword(keyword)
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = current_overview_keyword(tab)
        if last == expected:
            return last
        time.sleep(0.4)
    return last


def submit_keyword_overview(tab, keyword: str, country_code: str | None = None) -> str:
    """Search only when the current report is not already bound to this keyword and market.

    The home page has no country chip. Search first, then bind db= after the
    Keyword Overview route exists so English terms are not left on db=ca.
    """
    expected = normalize_keyword(keyword)
    current = current_overview_keyword(tab)
    wanted_db = str(country_code or "us").strip().casefold() or "us"
    url = tab.js("location.href", timeout=20)
    if current == expected and (country_code is None or database_from_url(url) == wanted_db):
        return "reuse_current_bound_report"
    if country_code and database_from_url(url) is not None:
        ensure_semrush_database(tab, wanted_db)
        url = tab.js("location.href", timeout=20)
        current = current_overview_keyword(tab)
        if current == expected and database_from_url(url) == wanted_db:
            return "reuse_current_bound_report"
    searched = False
    if current != expected:
        replace_search_input(tab, keyword)
        click_analyze(tab)
        searched = True
        if country_code:
            wait_for_overview_keyword(tab, keyword)
    if country_code:
        ensure_semrush_database(tab, wanted_db)
    return "search_bar_analyze" if searched else "database_selected"


def require_mirror_tab(tab, base_url: str = "https://sem.3ue.co") -> str:
    url = tab.js("location.href", timeout=20)
    if not url_matches_source(url, base_url):
        host = urllib.parse.urlsplit(str(url or "")).hostname or "missing"
        raise SemrushUiError(f"authorized tab left sem.3ue.co: {host}")
    return str(url)
