#!/usr/bin/env python3
"""Capture or import Website Keywords. Search Overview is not a full table."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from research_io import save_capture, safe_url
from semrush_source import normalize_keyword


def bound_website(url, host):
    try:
        p=urlsplit(str(url))
        if p.scheme!='https' or p.hostname not in ('sim.3ue.co','pro.similarweb.com'):
            return False
        query=p.fragment.split('?',1)[1] if '?' in p.fragment else p.query
        keys=parse_qs(query).get('key',[])
        return len(keys)==1 and keys[0].casefold()==str(host).casefold()
    except (ValueError,TypeError):
        return False


def classify_website_keywords_result(payload, text, host):
    """Terminal only on a bound WK table or the empty-table sentence for this host.

    Chip-only bodies and TABLE_JS ambiguous/no_new_rows are unbound, not no_data.
    """
    from sim_3ue_ui import (
        forbidden_findword_capture_url,
        website_keywords_capture_url,
        website_keywords_empty_table,
    )

    url = str((payload or {}).get("final_url") or "")
    if forbidden_findword_capture_url(url):
        return "forbidden"
    if not website_keywords_capture_url(url, host):
        return "unbound"
    if (payload or {}).get("keywords"):
        return "captured"
    if website_keywords_empty_table(text, host):
        return "no_data"
    return "unbound"


def completeness(rows, *, report_type, scope_matches, reported_total=None, stop_reason=None):
    unique=len({normalize_keyword(r.get('keyword','')) for r in rows if r.get('keyword')})
    valid_total=isinstance(reported_total,int) and not isinstance(reported_total,bool) and reported_total>=0
    expected=min(100,reported_total) if valid_total else 100
    complete=(report_type=='website_keywords' and scope_matches is True
              and stop_reason in (None,'scope_end') and unique==expected
              and len(rows)==unique and (unique==100 or valid_total))
    return dict(scope='first_100_filtered_keywords',reported_total=reported_total,
                captured_count=len(rows),unique_count=unique,
                completeness='complete' if complete else 'partial',
                stop_reason=stop_reason or ('scope_end' if complete else 'scope_unverified'))


def import_capture(data, out, *, base_dir):
    host=data.get('host','')
    if not host or '/' in host or '..' in host or not bound_website(data.get('final_url',''),host):
        raise ValueError('full report must bind key= to the requested host')
    if data.get('report_type')!='website_keywords':
        raise ValueError('Search Overview summary is not a full Website Keywords report')
    if 'search-overview' in data['final_url']:
        raise ValueError('summary route cannot be imported as a full report')
    for field in ('market','window','filters','sort'):
        if not data.get(field):raise ValueError(f'{field} evidence is required')
    if data.get('source_host') != urlsplit(data['final_url']).hostname:
        raise ValueError('source_host mismatch')
    rows=data.get('keywords')
    if not isinstance(rows,list):raise ValueError('keywords must be a list')
    evidence=[]
    for filename in data.get('evidence_files',[]):
        path=Path(filename)
        if not path.is_absolute():path=Path(base_dir)/path
        raw=path.read_bytes()
        evidence.append(dict(name=path.name,sha256=hashlib.sha256(raw).hexdigest(),data=raw))
    if not evidence:raise ValueError('raw export or table snapshots are required')
    meta=completeness(rows,report_type=data['report_type'],scope_matches=data.get('scope_matches'),
                      reported_total=data.get('reported_total'),stop_reason=data.get('stop_reason'))
    payload={k:v for k,v in data.items() if k!='evidence_files'}
    payload.update(meta,kind='captured',final_url=safe_url(data['final_url']),
                   import_validation='structure_and_evidence_files_only',
                   evidence_review_required=True)
    dest,stored=save_capture(Path(out)/host,payload,json.dumps(rows,ensure_ascii=False))
    saved=[]
    for i,e in enumerate(evidence):
        target=dest/f'evidence-{i}-{e["name"]}'
        target.write_bytes(e['data'])
        saved.append(dict(path=str(target.resolve()),sha256=e['sha256']))
    stored['evidence_files']=saved
    from research_io import write_json
    write_json(dest/'capture.json',stored)
    return dict(path=str(dest),**meta)


KEYWORD_HEADER_RE = r"^(Keyword|Search Term|Search Terms|关键词|搜索词)(\s*\([\d,]+\))?$"

# Read cell boundaries rather than splitting column-rendered body text.
TABLE_JS = r"""(()=>{
 const hdr=/^(Keyword|Search Term|Search Terms|关键词|搜索词)(\s*\([\d,]+\))?$/i;
 const tables=[...document.querySelectorAll('table,[role="grid"],[role="table"]')];
 const options=tables.map(t=>({t,headers:[...t.querySelectorAll('thead th,[role="columnheader"]')].map(e=>e.innerText.trim())}))
 .filter(x=>x.headers.some(h=>hdr.test(h)));
 if(options.length!==1)return {url:location.href,text:document.body.innerText,error:'ambiguous_or_missing_full_table'};
 const {t,headers}=options[0];
 const rows=[...t.querySelectorAll('tbody tr,[role="row"]')].map(r=>[...r.querySelectorAll('td,[role="cell"],[role="gridcell"]')].map(c=>c.innerText.trim())).filter(r=>r.length===headers.length);
 let sc=t;while(sc && !(sc.scrollHeight>sc.clientHeight+2 && /auto|scroll/.test(getComputedStyle(sc).overflowY)))sc=sc.parentElement;
 const container=sc||document.scrollingElement;
 return {url:location.href,text:document.body.innerText,headers,rows,scrollTop:container.scrollTop,
 scrollHeight:container.scrollHeight,clientHeight:container.clientHeight};
})()"""
SCROLL_JS = r"""(()=>{const hdr=/^(Keyword|Search Term|Search Terms|关键词|搜索词)(\s*\(\d+\))?$/i;
 const tables=[...document.querySelectorAll('table,[role="grid"],[role="table"]')];
 const t=tables.find(t=>[...t.querySelectorAll('thead th,[role="columnheader"]')].some(e=>hdr.test(e.innerText.trim())));
 if(!t)return false;let sc=t;while(sc && !(sc.scrollHeight>sc.clientHeight+2 && /auto|scroll/.test(getComputedStyle(sc).overflowY)))sc=sc.parentElement;
 const c=sc||document.scrollingElement;c.scrollTop=__POSITION__;c.dispatchEvent(new Event('scroll',{bubbles:true}));return true;})()"""


def _click_organic_website_keywords_cta(tab, host='') -> dict:
    """One visible '查看更多搜索词' whose href is Website Keywords for this host."""
    from sim_3ue_ui import click_organic_website_keywords_cta
    ok = click_organic_website_keywords_cta(tab, host)
    return {"ok": bool(ok)}


def collect(tab, host, *, market, window, filters, sort, scope_confirmed=False, reported_total=None, wait=90):
    """Select the host, stay on Website Keywords, then scrape the visible table.

    Already on Website Keywords with key=host: zero clicks. Switching hosts
    changes hash key= on that report. Quick Search is last resort and must not
    wait for Website Performance. Performance, landing pages, Search Overview
    and overview_2 are not accepted captures.
    """
    from research_io import safe_url
    from sim_3ue_ui import (
        bind_website_keywords_host,
        read_mirror_report_state,
        report_url_is_target,
        website_keywords_capture_url,
    )

    state = read_mirror_report_state(tab)
    if report_url_is_target(state.get("url") or "", "website_keywords", host):
        selection = {
            "status": "selected",
            "domain": host,
            "final_url": state.get("url"),
            "selection_mode": "already_bound",
        }
        nav = {
            "status": "navigated",
            "report": "website_keywords",
            "final_url": state.get("url"),
            "clicked": False,
            "navigation_mode": "already_on_website_keywords",
        }
    else:
        selection = bind_website_keywords_host(tab, host, timeout=wait)
        mode = selection.get("selection_mode") or "hash_key"
        nav = {
            "status": "navigated",
            "report": "website_keywords",
            "final_url": selection.get("final_url"),
            "clicked": mode not in ("already_bound", "hash_key", "hash_from_bound_key"),
            "navigation_mode": mode,
        }
    final = str(nav.get("final_url") or "")
    if not website_keywords_capture_url(final, host):
        raise ValueError(
            "Open and verify the full Website Keywords report first; summary is not accepted"
        )
    payload, raw = collect_table(
        tab,
        host,
        market=market,
        window=window,
        filters=filters,
        sort=sort,
        scope_confirmed=scope_confirmed,
        reported_total=reported_total,
        wait=wait,
    )
    payload["selection"] = selection
    payload["navigation"] = nav
    if final:
        payload["final_url"] = safe_url(final)
    return payload, raw


def collect_table(tab, host, *, market, window, filters, sort, scope_confirmed=False, reported_total=None, wait=60):
    import time
    from sem_keywords import number, stop_from_text
    from sim_3ue_ui import forbidden_findword_capture_url
    snapshots=[]; rows=[]; seen=set(); stagnant=0; stop=None
    field_names={'site_search_clicks_window':('Clicks','点击量'),
                 'sim_volume':('Volume','Search Volume','搜索量','规模'),
                 'sim_kd':('KD','Keyword Difficulty','关键词难度'),
                 'zero_click_percent':('Zero-Click %','零点击'),
                 'top_url':('Top URL','热门 URL','网址')}

    def ingest(state):
        nonlocal stop, reported_total
        url=state.get('url','')
        if not bound_website(url,host) or forbidden_findword_capture_url(url):
            stop='unbound_report'; return 0
        stop=stop_from_text(state.get('text',''))
        if stop: return 0
        err=state.get('error')
        if err=='ambiguous_or_missing_full_table':
            return 0
        if err:
            stop=err
            return 0
        headers=state['headers']
        key_index=next(i for i,h in enumerate(headers) if re.match(KEYWORD_HEADER_RE, h, re.I))
        if reported_total is None:
            counted=re.search(r'\(([\d,]+)\)', headers[key_index])
            if counted:
                reported_total=int(counted.group(1).replace(',',''))
        added=0
        for cells in state.get('rows',[]):
            word=normalize_keyword(cells[key_index])
            if not word or word in seen:continue
            seen.add(word); raw=dict(zip(headers,cells))
            row=dict(keyword=word,raw_columns=raw)
            for field,names in field_names.items():
                value=next((raw[k] for k in names if k in raw),None)
                if value is not None:row[field]=value if field=='top_url' else number(value)
            rows.append(row); added+=1
            if len(rows)==100:break
        return added

    initial=tab.js(TABLE_JS,timeout=15)
    if not bound_website(initial.get('url',''),host) or forbidden_findword_capture_url(initial.get('url','')):
        raise ValueError('Open and verify the full Website Keywords report first; summary is not accepted')
    snapshots.append(initial)
    ingest(initial)
    reached=len(rows)==100 or (isinstance(reported_total,int) and len(rows)==reported_total)
    if not stop and not reached:
        tab.js(SCROLL_JS.replace('__POSITION__','0'),timeout=10)
        deadline=time.monotonic()+wait
        while time.monotonic()<deadline:
            state=tab.js(TABLE_JS,timeout=15);snapshots.append(state)
            before=len(rows)
            ingest(state)
            if stop:break
            if len(rows)==100:break
            if isinstance(reported_total,int) and len(rows)==reported_total:break
            stagnant=stagnant+1 if len(rows)==before else 0
            if stagnant>=3:stop='no_new_rows_total_unverified';break
            tab.js(SCROLL_JS.replace('__POSITION__','c.scrollTop+Math.max(100,c.clientHeight*0.7)'),timeout=10)
            time.sleep(0.5)
        else:stop='capture_timeout'
    last=snapshots[-1] if snapshots else initial
    meta=completeness(rows,report_type='website_keywords',scope_matches=scope_confirmed,
                      reported_total=reported_total,stop_reason=stop)
    payload=dict(host=host,source_host=urlsplit(last['url']).hostname,final_url=safe_url(last['url']),
                 report_type='website_keywords',kind='captured' if rows else 'stop',
                 stop_kind=stop if stop in ('unbound_report','quota_exhausted','requires_intervention','login_required','trial_ended') else None,
                 market=market,window=window,filters=filters,sort=sort,scope_matches=scope_confirmed,
                 keywords=rows,**meta)
    return payload,json.dumps(snapshots,ensure_ascii=False)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--import-json',type=Path)
    mode.add_argument('--target-id')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--host');p.add_argument('--market');p.add_argument('--window')
    p.add_argument('--filters');p.add_argument('--sort')
    p.add_argument('--scope-confirmed',action='store_true',help='Caller verified report market/window/filters/sort and first-page scope')
    p.add_argument('--reported-total',type=int)
    a=p.parse_args(argv)
    if a.import_json:
        result=import_capture(json.loads(a.import_json.read_text()),a.out,base_dir=a.import_json.parent)
    else:
        if not all((a.host,a.market,a.window,a.filters,a.sort)):p.error('Live capture requires host, market, window, filters and sort')
        from cdp import Tab
        from research_io import provider_lock
        with provider_lock('sim'):
            tab=Tab.attach_existing(a.target_id)
            try:
                tab.enable()
                payload,raw=collect(tab,a.host,market=a.market,window=a.window,filters=a.filters,sort=a.sort,
                                    scope_confirmed=a.scope_confirmed,reported_total=a.reported_total)
                dest,stored=save_capture(a.out/a.host,payload,raw)
                result=dict(path=str(dest),completeness=stored['completeness'],captured_count=stored['captured_count'],stop_kind=stored.get('stop_kind'))
            finally:tab.close()
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result.get('completeness')=='complete' else 75


if __name__=='__main__':raise SystemExit(main())
