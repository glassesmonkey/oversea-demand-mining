#!/usr/bin/env python3
"""v2: preserve source rows, require task reviews, gate on SIM 规模; SEM only fills unique fields."""
from __future__ import annotations
import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from research_io import identity, jsonl, read_jsonl, run_id, write_json, write_text
from semrush_source import normalize_keyword
from sem_keywords import load_metrics, number
from site_screen import is_downloader_tos
from website_keywords import bound_website

POLICY_VERSION = '2026-09-07-sim-authority'
GLOBAL_VOLUME_MIN = 3000
MODELS = {'saas', 'paid_tool', 'ads', 'affiliate', 'trend'}
TASK_QUALIFIERS = re.compile(r'\b(alternatives?|export|convert|converter|template|generator|maker|bulk|batch|vs|comparison|integration|extract|download)\b', re.I)
NAVIGATION = re.compile(r'\b(log\s?in|sign\s?in|official website|account login)\b|官网|登录', re.I)


def is_brand_nav(keyword, host=''):
    # Only explicit navigation. Domain substrings are not reliable evidence of intent.
    return bool(NAVIGATION.search(keyword) and not TASK_QUALIFIERS.search(keyword))


def is_paid_only(organic, paid):
    return number(organic) == 0 and number(paid) == 100


def classify_keyword(keyword, host, *, organic_share_percent=None, paid_share_percent=None, sim_volume=None, review=None):
    keyword = normalize_keyword(keyword)
    decision, reason = 'hold', 'needs_task_review'
    if is_brand_nav(keyword, host):
        decision, reason = 'reject', 'brand_nav'
    elif is_downloader_tos('', keyword):
        decision, reason = 'reject', 'downloader_tos'
    if review:
        decision, reason = review['decision'], review['reason']
        if (is_brand_nav(keyword, host) or is_downloader_tos('', keyword)) and decision == 'send_sem':
            raise ValueError(f'{keyword}: explicit navigation/downloader cannot be sent without correcting the source classification')
    return dict(keyword=keyword, host=host, coarse_decision=decision, reason=reason,
                keep_for_sem=decision == 'send_sem',
                source_channel='paid_only' if is_paid_only(organic_share_percent, paid_share_percent) else 'organic_or_mixed')


def volume_status(volume, model, exception_reason=''):
    value = number(volume)
    if value is None:
        return 'needs_volume_evidence'
    if model in ('saas', 'paid_tool'):
        return 'eligible_for_serp' if value >= GLOBAL_VOLUME_MIN else 'below_global_volume_min'
    if model == 'ads':
        return 'eligible_for_serp' if value >= GLOBAL_VOLUME_MIN or exception_reason.strip() else 'below_ads_priority'
    if model == 'trend' and not exception_reason.strip():
        return 'needs_trend_evidence'
    return 'eligible_for_serp' if value > 0 else 'needs_demand_evidence'


REVIEW_FIELDS = (
    'keyword', 'model', 'audience', 'task', 'output', 'landing_type', 'reason',
    'sim_volume', 'sw_kd', 'sw_kd_label', 'sim_clicks', 'zero_click',
    'cpc_range', 'paid_competition', 'total_spend', 'serp_mix', 'top_sites', 'top_urls',
    'source_hosts', 'source_clicks', 'source_channel',
    'sem_intent', 'sem_serp_urls', 'sem_serp_status',
    'sem_global_volume', 'sem_country_volume', 'sem_kd', 'sem_cpc',
    'volume_status', 'keep_for_sem', 'completeness',
    'sim_overview_path', 'sem_capture_path',
)


def _cell(value):
    if value is None or value is False:
        return '' if value is None else 'false'
    if value is True:
        return 'true'
    if isinstance(value, (list, tuple)):
        return ' | '.join(_cell(v) for v in value if v not in (None, ''))
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


def _join_serp_urls(links):
    urls = []
    for item in links or []:
        if isinstance(item, dict):
            url = item.get('url') or item.get('text')
        else:
            url = item
        if url:
            urls.append(str(url))
    return ' | '.join(urls)


def compact_sim_metrics(overview):
    if not overview:
        return None
    keys = ('volume', 'clicks', 'zero_click', 'sw_kd', 'sw_kd_label', 'paid_competition',
            'cpc_range', 'total_spend', 'serp_mix', 'top_sites', 'top_urls', 'no_data')
    return {k: overview.get(k) for k in keys if overview.get(k) not in (None, '', '-')}


def review_sheet_row(item):
    review = item.get('review') or {}
    sim = item.get('sim_metrics') or {}
    sem = item.get('metrics') or {}
    sources = item.get('sources') or []
    table_kd = []
    clicks = []
    for source in item.get('source_rows') or []:
        kd = number(source.get('sim_kd'))
        if kd is not None:
            table_kd.append(kd)
        host = source.get('host') or ''
        click = source.get('site_search_clicks_window')
        if host or click is not None:
            clicks.append(f'{host}:{click}' if click is not None else host)
    unique_kd = set(table_kd)
    sw_kd = sim.get('sw_kd') if sim.get('sw_kd') not in (None, '') else (next(iter(unique_kd)) if len(unique_kd) == 1 else None)
    channels = sorted({s.get('source_channel') for s in sources if s.get('source_channel')})
    completeness = sorted({s.get('completeness') for s in sources if s.get('completeness')})
    return dict(
        keyword=item.get('keyword'),
        model=review.get('model') or item.get('model') or '',
        audience=review.get('audience') or '',
        task=review.get('task') or '',
        output=review.get('output') or '',
        landing_type=review.get('landing_type') or '',
        reason=review.get('reason') or item.get('reason') or '',
        sim_volume=item.get('sim_volume'),
        sw_kd=sw_kd,
        sw_kd_label=sim.get('sw_kd_label') or '',
        sim_clicks=sim.get('clicks') or '',
        zero_click=sim.get('zero_click') or '',
        cpc_range=sim.get('cpc_range') or '',
        paid_competition=sim.get('paid_competition') or '',
        total_spend=sim.get('total_spend') or '',
        serp_mix=_cell(sim.get('serp_mix')),
        top_sites=_cell(sim.get('top_sites')),
        top_urls=_cell(sim.get('top_urls')),
        source_hosts=' | '.join(s.get('host') for s in sources if s.get('host')),
        source_clicks=' | '.join(clicks),
        source_channel=' | '.join(channels),
        sem_intent=sem.get('intent') or '',
        sem_serp_urls=_join_serp_urls(sem.get('serp_links')),
        sem_serp_status=sem.get('serp_review_status') or '',
        sem_global_volume=sem.get('sem_global_volume') if sem else '',
        sem_country_volume=sem.get('sem_country_volume') if sem else '',
        sem_kd=sem.get('sem_kd') if sem else '',
        sem_cpc=sem.get('cpc') if sem else '',
        volume_status=item.get('volume_status') or '',
        keep_for_sem=item.get('keep_for_sem'),
        completeness=' | '.join(completeness),
        sim_overview_path=item.get('sim_overview_path') or '',
        sem_capture_path=(sem.get('capture_path') if sem else '') or '',
    )


def review_sheet_csv(ledger):
    rows = [r for r in ledger if r.get('keep_for_serp')]
    rows.sort(key=lambda r: (r.get('sim_volume') is None, -(number(r.get('sim_volume')) or 0), r.get('keyword') or ''))
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(REVIEW_FIELDS), extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    for item in rows:
        writer.writerow({k: _cell(v) for k, v in review_sheet_row(item).items()})
    return buf.getvalue()


def load_sim_overviews(sim_dir):
    results = {}
    root = Path(sim_dir)
    if not root.exists():
        return results
    paths = sorted(root.glob('runs/*/capture.json')) + sorted(p for p in root.glob('*.json') if p.name not in {'summary.json'})
    for path in paths:
        data = json.loads(path.read_text())
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            key = normalize_keyword(item.get('keyword', ''))
            if not key:
                continue
            has_volume = number(item.get('volume') or item.get('sim_volume')) is not None
            if not has_volume and not item.get('no_data'):
                continue
            rec = dict(item, capture_path=str(path.resolve()))
            prev = results.get(key)
            if prev is None or str(item.get('collected_at') or '') >= str(prev.get('collected_at') or ''):
                results[key] = rec
    return results


def resolve_sim_volume(sources, overview=None):
    if overview:
        value = number(overview.get('volume') or overview.get('sim_volume'))
        if value is not None:
            return value
        if overview.get('no_data'):
            return None
    values = []
    for row in sources:
        value = number(row.get('sim_volume'))
        if value is not None:
            values.append(value)
    unique = set(values)
    if len(unique) == 1:
        return values[0]
    return None


def sem_report_ready(metric):
    return bool(metric and metric.get('report_bound') is True and metric.get('kind') in ('captured', 'no_data'))


SEND_VOLUME_STATUSES = {
    'eligible_for_serp', 'below_global_volume_min', 'below_ads_priority',
    'needs_volume_evidence', 'needs_trend_evidence', 'needs_demand_evidence',
}


def inspect_findword_snapshot(ledger, csv_text=''):
    """Fail-closed 找词 check. complete only when every send_sem word has SIM 规模
    or typed overview no_data, and keep-for-serp rows are all sim_volume >= 3000."""
    errors = []
    send = [r for r in ledger if r.get('coarse_decision') == 'send_sem']
    for row in send:
        keyword = row.get('keyword') or ''
        status = row.get('volume_status')
        if status not in SEND_VOLUME_STATUSES:
            errors.append(f'{keyword}: illegal volume_status {status}')
        vol = number(row.get('sim_volume'))
        no_data = bool((row.get('sim_metrics') or {}).get('no_data'))
        if row.get('keep_for_serp'):
            if vol is None:
                errors.append(f'{keyword}: keep_for_serp without SIM 规模; SEM monthly volume cannot admit')
            elif vol < GLOBAL_VOLUME_MIN:
                errors.append(f'{keyword}: keep_for_serp sim_volume {vol} < 3000')
        if status == 'needs_volume_evidence' and not no_data:
            errors.append(f'{keyword}: send_sem lacks SIM 规模 and typed no_data')
    if csv_text and csv_text.strip():
        reader = csv.DictReader(io.StringIO(csv_text.lstrip('\ufeff')))
        for row in reader:
            keyword = row.get('keyword') or ''
            vol = number(row.get('sim_volume'))
            if vol is None:
                errors.append(f'csv {keyword}: missing SIM 规模')
            elif vol < GLOBAL_VOLUME_MIN:
                errors.append(f'csv {keyword}: sim_volume {vol} < 3000')
    complete = not errors
    return {
        'complete': complete,
        'errors': errors,
        'n_send_sem': len(send),
        'n_keep_for_serp': sum(1 for r in send if r.get('keep_for_serp')),
        'n_needs_volume': sum(1 for r in send if r.get('volume_status') == 'needs_volume_evidence'
                              and not (r.get('sim_metrics') or {}).get('no_data')),
    }


def iter_capture_files(captures_dir):
    # Prefer immutable snapshots to a compatibility latest view, but keep distinct old observations.
    result = []
    for host_dir in sorted(Path(captures_dir).iterdir()):
        if not host_dir.is_dir():
            continue
        runs = sorted(host_dir.glob('runs/*/capture.json'))
        if runs:
            result.extend(runs)
        elif (host_dir / 'capture.json').exists():
            result.append(host_dir / 'capture.json')
    return result


def rows_from_capture(path):
    payload = json.loads(Path(path).read_text())
    out = []
    for index, item in enumerate(payload.get('keywords') or []):
        if not str(item.get('keyword') or '').strip():
            continue
        keyword = normalize_keyword(item['keyword'])
        source_id = identity(json.dumps([payload.get('host'), payload.get('source_host'),
            payload.get('window_label') or payload.get('window'),
            payload.get('collected_at') or payload.get('collected_at_asia_shanghai'),
            payload.get('raw_sha256'), index, item], ensure_ascii=False, sort_keys=True))
        row = dict(item, keyword=keyword, original_keyword=item['keyword'],
                   host=payload.get('host') or Path(path).parent.name,
                   source_record_id=source_id, raw_record=item,
                   capture_path=str(Path(path).resolve()),
                   source_host=payload.get('source_host'),
                   market=payload.get('market'), window_label=payload.get('window_label') or payload.get('window'),
                   collected_at=payload.get('collected_at') or payload.get('collected_at_asia_shanghai'),
                   report_type=payload.get('report_type', 'search_overview_summary'),
                   completeness=payload.get('completeness', 'legacy_unverified'))
        # A partial report can contribute bound rows, but never claim complete website coverage.
        row['source_valid'] = (payload.get('kind') in ('captured', 'partial', None)
                               and not payload.get('stop_kind')
                               and payload.get('source_host') in ('sim.3ue.co', 'pro.similarweb.com')
                               and bound_website(payload.get('final_url', ''), row['host']))
        out.append(row)
    return out


def load_reviews(path, rows):
    if path is None:
        return {}
    ids = {r['source_record_id']: r['keyword'] for r in rows}
    reviews = {}
    for review in read_jsonl(path):
        key = normalize_keyword(review.get('keyword', ''))
        if not key or key in reviews:
            raise ValueError('duplicate or empty review keyword')
        if review.get('decision') not in {'send_sem', 'hold', 'reject'} or not str(review.get('reason', '')).strip():
            raise ValueError(f'{key}: decision and reason required')
        refs = review.get('source_record_ids') or []
        if not isinstance(refs, list) or not refs or any(ids.get(x) != key for x in refs):
            raise ValueError(f'{key}: source_record_ids must reference this keyword in this capture set')
        if review['decision'] == 'send_sem':
            if review.get('model') not in MODELS:
                raise ValueError(f'{key}: model required')
            for field in ('audience', 'task', 'output', 'landing_type'):
                if not str(review.get(field, '')).strip():
                    raise ValueError(f'{key}: {field} required')
        reviews[key] = review
    return reviews


def build_ledger(rows, reviews, metrics, sim_overviews=None):
    grouped = {}
    for row in rows:
        grouped.setdefault(row['keyword'], []).append(row)
    ledger = []
    sim_overviews = sim_overviews or {}
    for key, sources in grouped.items():
        review = reviews.get(key)
        base = classify_keyword(key, sources[0]['host'], review=review)
        valid = any(r['source_valid'] for r in sources)
        if not valid:
            base.update(coarse_decision='hold', reason='source_unbound_or_stopped', keep_for_sem=False)
        metric = metrics.get(key)
        overview = sim_overviews.get(key)
        sim_volume = resolve_sim_volume(sources, overview)
        model = (review or {}).get('model')
        status = base['coarse_decision']
        send = valid and base['coarse_decision'] == 'send_sem'
        if send:
            status = volume_status(sim_volume, model, (review or {}).get('volume_exception_reason', ''))
        volume_ok = status == 'eligible_for_serp'
        sem_ready = sem_report_ready(metric)
        # no_data is a completed query with a missing-evidence decision, not an automatic requery loop.
        base.update(keyword_id=identity(key), policy_version=POLICY_VERSION,
                    source_record_ids=[r['source_record_id'] for r in sources],
                    sources=[dict(source_record_id=r['source_record_id'], host=r['host'], capture_path=r['capture_path'],
                                  completeness=r['completeness'], source_channel=classify_keyword(key,r['host'],
                                  organic_share_percent=r.get('organic_share_percent'),paid_share_percent=r.get('paid_share_percent'))['source_channel']) for r in sources],
                    source_rows=[dict(host=r.get('host'), site_search_clicks_window=r.get('site_search_clicks_window'),
                                      sim_kd=r.get('sim_kd'), organic_share_percent=r.get('organic_share_percent'),
                                      paid_share_percent=r.get('paid_share_percent')) for r in sources],
                    review=review, model=model, metrics=metric, sim_volume=sim_volume,
                    sim_metrics=compact_sim_metrics(overview),
                    sim_overview_path=(overview or {}).get('capture_path'),
                    volume_status=status,
                    keep_for_sim=send and status == 'needs_volume_evidence',
                    keep_for_sem=send and volume_ok and not sem_ready,
                    keep_for_serp=send and volume_ok,
                    recommendation_status='not_evaluated')
        ledger.append(base)
    return ledger


def write_outputs(out_dir, rows, ledger, captures=None):
    out_dir = Path(out_dir)
    if (out_dir/'summary.json').exists():
        old=json.loads((out_dir/'summary.json').read_text())
        if old.get('schema_version') != 2:
            raise ValueError('Legacy output directory: use a new source-keywords-v2 directory; do not overwrite the active pack')
    run = out_dir/'runs'/run_id()
    run.mkdir(parents=True)
    by_key = {r['keyword']:r for r in ledger}
    source_rows = [dict(r, coarse_decision=by_key[r['keyword']]['coarse_decision'],
                        reason=by_key[r['keyword']]['reason'], volume_status=by_key[r['keyword']]['volume_status']) for r in rows]
    template = [dict(keyword=r['keyword'], decision='hold', reason='needs_task_review',
                     source_record_ids=r['source_record_ids'], audience='', task='', output='',
                     landing_type='', model='saas') for r in ledger if not r['review']]
    backfill = {}
    for r in rows:
        if r['completeness'] != 'complete':
            backfill.setdefault(r['host'],dict(host=r['host'],reason=r['completeness'],capture_paths=[]))['capture_paths'].append(r['capture_path'])
    for capture in captures or []:
        if capture['completeness'] != 'complete':
            backfill.setdefault(capture['host'],dict(host=capture['host'],reason=capture['completeness'],capture_paths=[]))['capture_paths'].append(capture['capture_path'])
    for r in backfill.values():
        r['capture_paths']=sorted(set(r['capture_paths']))
    summary=dict(schema_version=2,policy_version=POLICY_VERSION,n_rows=len(rows),n_keywords=len(ledger),
                 n_keep_for_sim=sum(r['keep_for_sim'] for r in ledger),
                 n_keep_for_sem=sum(r['keep_for_sem'] for r in ledger),n_keep_for_serp=sum(r['keep_for_serp'] for r in ledger),
                 decisions=dict(Counter(r['volume_status'] for r in ledger)),
                 gate_field='sim_volume',saas_gate='>=3000',ads_priority='>=3000',
                 partial_hosts=len(backfill), recommendation_complete=False)
    csv_out=io.StringIO()
    fields=['keyword','original_keyword','host','source_record_id','source_channel','source_host','market',
            'window_label','completeness','coarse_decision','reason','volume_status','capture_path','raw_record']
    writer=csv.DictWriter(csv_out,fieldnames=fields,extrasaction='ignore');writer.writeheader()
    for r in source_rows:
        writer.writerow(dict(r,source_channel=classify_keyword(r['keyword'],r['host'],organic_share_percent=r.get('organic_share_percent'),paid_share_percent=r.get('paid_share_percent'))['source_channel'],raw_record=json.dumps(r['raw_record'],ensure_ascii=False)))
    files={'source-keywords.jsonl':jsonl(source_rows),'source-keywords.csv':csv_out.getvalue(),
           'keyword-ledger.jsonl':jsonl(ledger),'capture-ledger.jsonl':jsonl(captures or []),'review-template.jsonl':jsonl(template),
           'backfill-hosts.jsonl':jsonl(backfill.values()),'summary.json':json.dumps(summary,ensure_ascii=False,indent=2)+'\n',
           'keep-for-sim.txt':''.join(r['keyword']+'\n' for r in ledger if r['keep_for_sim']),
           'keep-for-sem.txt':''.join(r['keyword']+'\n' for r in ledger if r['keep_for_sem']),
           'keep-for-serp.txt':''.join(r['keyword']+'\n' for r in ledger if r['keep_for_serp']),
           'keep-for-serp.csv':'\ufeff'+review_sheet_csv(ledger)}
    for name,text in files.items():write_text(run/name,text)
    for name,text in files.items():write_text(out_dir/name,text)
    return summary


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--captures-dir',type=Path,required=True)
    p.add_argument('--reviews',type=Path)
    p.add_argument('--sem-dir',type=Path)
    p.add_argument('--sim-dir',type=Path)
    p.add_argument('--market',default='us')
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args(argv)
    paths=iter_capture_files(args.captures_dir)
    rows=[r for path in paths for r in rows_from_capture(path)]
    captures=[]
    for path in paths:
        payload=json.loads(path.read_text())
        captures.append(dict(host=payload.get('host') or path.parent.name,capture_path=str(path.resolve()),
                             kind=payload.get('kind'),completeness=payload.get('completeness','legacy_unverified'),
                             keyword_count=len(payload.get('keywords') or [])))
    reviews=load_reviews(args.reviews,rows)
    metrics=load_metrics(args.sem_dir,args.market) if args.sem_dir else {}
    sim_overviews=load_sim_overviews(args.sim_dir) if args.sim_dir else {}
    summary=write_outputs(args.out,rows,build_ledger(rows,reviews,metrics,sim_overviews),captures)
    print(json.dumps(summary,ensure_ascii=False))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
