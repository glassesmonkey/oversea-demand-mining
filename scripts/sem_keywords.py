#!/usr/bin/env python3
"""SEM Keyword Overview: typed metrics, immutable raw evidence and independent resume."""
from __future__ import annotations
import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from semrush_source import keyword_from_url, normalize_keyword, url_matches_source
from research_io import checkpoint, gate_state, provider_lock, safe_url, save_capture, write_json

LABELS = {
    'sem_global_volume': ('全球搜索量', 'Global Volume', 'Global volume'),
    'sem_country_volume': ('搜索量', 'Volume'),
    'sem_kd': ('关键词难度', 'Keyword Difficulty', 'Keyword Difficulty %'),
    'cpc': ('CPC', 'CPC (USD)'),
}


def number(value):
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip().replace(',', '').replace('$', '').replace('%', '')
    match = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([KMB万亿]?)', text, re.I)
    if not match:
        return None
    return float(match[1]) * {'': 1, 'K': 1000, 'M': 1000000, 'B': 1000000000,
                             '万': 10000, '亿': 100000000}.get(match[2].upper(), 1)


def stop_from_text(text):
    for kind, pattern in [
        ('quota_exhausted', r'今日配额.{0,12}(?:耗尽|用完)|daily (?:quota|limit).{0,20}(?:exhausted|reached)'),
        ('trial_ended', r'试用.{0,8}(?:结束|到期)|trial (?:has )?(?:ended|expired)'),
        ('login_required', r'请(?:先|重新)登录|sign in to (?:continue|access)|session expired'),
        ('requires_intervention', r'verify (?:you are|that you are) human|完成.{0,5}验证|人机验证'),
    ]:
        if re.search(pattern, text, re.I):
            return kind
    return None


def parse_report(text, url, keyword, market='us', links=None):
    from sem_3ue_ui import database_from_url, SEMRUSH_DB_LABELS
    base = dict(keyword=keyword, market=market, source_host='sem.3ue.co',
                final_url=safe_url(url), report_type='keyword_overview', report_bound=False)
    stop = stop_from_text(text)
    if not url_matches_source(url):
        stop = 'cross_host'
    if stop:
        return dict(base, kind='stop', stop_kind=stop)
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    heading = next((i for i, s in enumerate(lines) if s in ('关键词概览:', '关键词概览：', 'Keyword Overview:', 'Keyword Overview')), None)
    if (heading is None or heading + 1 >= len(lines)
            or normalize_keyword(lines[heading + 1]) != normalize_keyword(keyword)
            or keyword_from_url(url) != normalize_keyword(keyword) or database_from_url(url) != market):
        return dict(base, kind='unsettled', stop_kind='report_unbound')
    header = lines[heading + 2:heading + 9]
    label = SEMRUSH_DB_LABELS.get(market)
    english = {'us': 'United States', 'uk': 'United Kingdom', 'ca': 'Canada', 'jp': 'Japan',
               'de': 'Germany', 'fr': 'France', 'au': 'Australia'}
    if label not in header and english.get(market) not in header:
        return dict(base, kind='unsettled', stop_kind='market_body_unbound')
    base['report_bound'] = True
    base['device'] = next((s for s in header if s in ('桌面设备', 'Desktop', '移动设备', 'Mobile')), None)
    if base['device'] not in ('桌面设备', 'Desktop'):
        return dict(base, kind='unsettled', stop_kind='device_unbound')
    base['report_date'] = next((s for s in header if re.search(r'20\d\d', s)), None)
    section = lines[heading + 2:]
    end = next((i for i, s in enumerate(section) if s in ('关键词意见', 'Keyword ideas', 'Keyword Ideas')), len(section))
    metrics = section[:end]
    values = {}
    for field, labels in LABELS.items():
        index = next((i for i, s in enumerate(metrics) if s in labels), None)
        values[field] = number(metrics[index + 1]) if index is not None and index + 1 < len(metrics) else None
    intent_index = next((i for i, s in enumerate(metrics) if s in ('意图', 'Intent')), None)
    values['intent'] = metrics[intent_index + 1] if intent_index is not None and intent_index + 1 < len(metrics) and metrics[intent_index + 1] not in ('趋势', 'Trend') else None
    # Missing cards are not zero, and a heading-only loading shell is not a report.
    if values['sem_global_volume'] is None:
        if re.search(r'没有.{0,5}(?:关键词|关键字)数据|no (?:keyword )?data (?:found|available)', text, re.I):
            return dict(base, **values, kind='no_data', stop_kind=None)
        return dict(base, **values, kind='unsettled', stop_kind='metrics_loading_or_missing')
    serp_match = re.search(r'(?:SERP 分析|SERP分析|SERP Analysis|SERP analysis)', text)
    serp_text = text[serp_match.start():] if serp_match else ''
    return dict(base, **values, kind='captured', stop_kind=None,
                missing_fields=[f for f in LABELS if values[f] is None],
                serp_text=serp_text, serp_links=links or [],
                serp_review_status='pending' if serp_text else 'missing',
                trend_status='see_raw_chart' if '趋势' in text or 'Trend' in text else 'missing')


def collect(tab, keyword, market='us', wait=90):
    from sem_3ue_ui import require_mirror_tab, submit_keyword_overview
    require_mirror_tab(tab)
    before = tab.js('({url:location.href,text:document.body.innerText})', timeout=15)
    pre_stop = stop_from_text(before.get('text', '')) if isinstance(before, dict) else None
    if pre_stop:
        return dict(kind='stop', stop_kind=pre_stop, keyword=keyword, market=market,
                    source_host='sem.3ue.co', report_bound=False), before['text']
    submit_keyword_overview(tab, keyword, country_code=market)
    deadline = time.monotonic() + wait
    text, result = '', {}
    while time.monotonic() < deadline:
        state = tab.js('({url:location.href,text:document.body.innerText})', timeout=15)
        if not isinstance(state, dict) or 'text' not in state:
            raise RuntimeError('page_state_unavailable')
        text = state['text']
        result = parse_report(text, state['url'], keyword, market)
        if result['kind'] in ('captured', 'no_data', 'stop'):
            if result['kind'] == 'captured':
                # Only links within the actual SERP section; marketing placeholders do not qualify.
                links = tab.js('''(()=>{const h=[...document.querySelectorAll('h2,h3,[role="heading"]')].find(e=>/SERP.*(?:分析|Analysis)/i.test(e.innerText)); if(!h)return [];const p=h.parentElement;return [...p.querySelectorAll('a[href]')].map(e=>({text:e.innerText,url:e.href}));})()''', timeout=10)
                result['serp_links'] = [dict(text=x.get('text', ''), url=safe_url(x['url'])) for x in (links or []) if isinstance(x, dict) and str(x.get('url', '')).startswith('https://')]
            return result, text
        time.sleep(1)
    return dict(result, kind='stop', stop_kind='timeout_or_unrecognized'), text


def load_metrics(out, market='us'):
    results = {}
    for path in sorted(Path(out).glob('runs/*/capture.json')):
        data = json.loads(path.read_text())
        if (data.get('source_host') == 'sem.3ue.co' and data.get('market') == market
                and data.get('device') in ('桌面设备', 'Desktop')
                and data.get('report_bound') is True and data.get('kind') in ('captured', 'no_data')
                and keyword_from_url(data.get('final_url', '')) == normalize_keyword(data.get('keyword', ''))
                and parse_qs(urlsplit(data.get('final_url', '')).query).get('db') == [market]):
            key = normalize_keyword(data['keyword'])
            if key not in results or data.get('collected_at', '') >= results[key].get('collected_at', ''):
                results[key] = dict(data, capture_path=str(path.resolve()))
    return results


BATCH_HALT_STOPS = frozenset({
    'quota_exhausted', 'login_required', 'trial_ended', 'requires_intervention', 'cross_host',
})


def keep_for_sem_pending(pack, *, sem_dir=None, market='us'):
    """send_sem words in keep-for-sem.txt that still lack a bound SEM capture."""
    pack = Path(pack)
    path = pack / 'screen' / 'source-keywords-v2' / 'keep-for-sem.txt'
    if not path.is_file():
        return []
    out = Path(sem_dir) if sem_dir else pack / 'artifacts' / 'sem_keywords'
    cached = load_metrics(out, market) if out.exists() else {}
    pending = []
    for line in path.read_text(encoding='utf-8').splitlines():
        key = normalize_keyword(line)
        if key and key not in cached and key not in pending:
            pending.append(key)
    return pending


def run_queue(keywords, out, cp_path, market, collector, *, refresh=False, pause=None, limit=20):
    cached = {} if refresh else load_metrics(out, market)
    pending = list(dict.fromkeys(normalize_keyword(k) for k in keywords if k.strip()))
    pending = [k for k in pending if k not in cached]
    done = 0
    skipped = []
    attempted = 0
    for keyword in pending:
        if attempted >= limit:
            break
        attempted += 1
        try:
            payload, raw = collector(keyword)
        except Exception as error:
            payload, raw = dict(kind='stop', stop_kind='collector_error', keyword=keyword,
                                market=market, source_host='sem.3ue.co', error_type=type(error).__name__), ''
        dest, stored = save_capture(out, payload, raw)
        ok = payload.get('kind') in ('captured', 'no_data') and payload.get('report_bound') is True
        if ok:
            done += 1
            write_json(cp_path, dict(provider='sem', stop_kind=None, market=market, last_keyword=keyword))
        else:
            stop = payload.get('stop_kind') or 'unknown_stop'
            if stop in BATCH_HALT_STOPS:
                cp = checkpoint(stop, keyword=keyword,
                                provider='sem', market=market, artifact=str(dest.resolve()))
                write_json(cp_path, cp)
                return dict(action='checkpoint', completed=done, skipped=len(skipped),
                            remaining=len(pending) - attempted, **cp)
            skipped.append(keyword)
            write_json(cp_path, dict(provider='sem', stop_kind=None, market=market,
                                    last_skipped=keyword, skipped_stop_kind=stop,
                                    artifact=str(dest.resolve())))
        if pause and attempted < min(len(pending), limit):
            pause()
    return dict(action='complete' if attempted >= len(pending) else 'progress',
                completed=done, skipped=len(skipped), skipped_keywords=skipped,
                reused=len(keywords) - len(pending), remaining=len(pending) - attempted)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--file', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--checkpoint', type=Path)
    p.add_argument('--market', default='us')
    p.add_argument('--target-id')
    p.add_argument('--check-gate', action='store_true')
    p.add_argument('--retry-intervention', action='store_true')
    p.add_argument('--refresh', action='store_true')
    p.add_argument('--limit', type=int, default=20)
    p.add_argument('--wait', type=int, default=90)
    args = p.parse_args(argv)
    cp_path = args.checkpoint or args.out / 'sem-checkpoint.json'
    cp = json.loads(cp_path.read_text()) if cp_path.exists() else {}
    gate = gate_state(cp, retry_intervention=args.retry_intervention)
    if args.check_gate or gate != 'ready':
        print(json.dumps(dict(action=gate, provider='sem', checkpoint=cp), ensure_ascii=False))
        return 0 if gate == 'ready' else 75
    if not args.file or args.limit < 1:
        p.error('--file and a positive --limit are required')
    from sem_3ue_ui import SEMRUSH_DB_LABELS, require_mirror_tab
    if args.market not in SEMRUSH_DB_LABELS:
        p.error('unsupported --market')
    keywords = list(dict.fromkeys(k.strip() for k in args.file.read_text().splitlines() if k.strip()))
    cached = {} if args.refresh else load_metrics(args.out, args.market)
    if all(normalize_keyword(k) in cached for k in keywords):
        print(json.dumps(dict(action='complete', completed=0, reused=len(keywords), remaining=0)))
        return 0
    if not args.target_id:
        p.error('--target-id must identify the authorized SEM tab')
    from cdp import Tab
    from human_pacing import human_pause
    with provider_lock('sem'):
        tab = Tab.attach_existing(args.target_id)
        try:
            tab.enable(); require_mirror_tab(tab)
            result = run_queue(keywords, args.out, cp_path, args.market,
                               lambda k: collect(tab, k, args.market, args.wait),
                               refresh=args.refresh, pause=lambda: human_pause(35,55), limit=args.limit)
        finally:
            tab.close()
    print(json.dumps(result, ensure_ascii=False))
    return 75 if result['action'] == 'checkpoint' else 0


if __name__ == '__main__':
    raise SystemExit(main())
