#!/usr/bin/env python3
"""Guru / PeoplePerHour 付费任务采集（CDP 后台标签页 + 读 DOM）。

坑规避（本轮实战）：
- Guru 正确入口是 /d/jobs/ 与 /d/jobs/skill/<slug>/；猜的 /d/jobs/category/... 是 404。
  分页 /d/jobs/pg/N/，全站活跃单量级只有 200-300，可全量拉。
- Guru 卡片自带买家历史花费（"10,301 Spent"）与报价数——方法论要的预算证据，
  是它相对 Freelancer 的独特价值。
- PPH 卡片无稳定 class，用「含 /freelance-jobs/ 链接的最近祖先」启发式提取。
- 两站证据密度都远低于 Freelancer API，适合做旁证，不适合当批量聚类主力。

用法：
  python3 guru_pph.py --guru-pages 13 --out ./raw
  python3 guru_pph.py --pph-paths "" "?page=2" "/data" --out ./raw
  python3 guru_pph.py --guru-skill data-entry --out ./raw
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp import Tab

GURU_JS = r"""(()=>[...document.querySelectorAll('.record.jobRecord')].map(e=>{
  const links=[...e.querySelectorAll('a[href]')].map(a=>a.getAttribute('href')||'');
  const a=e.querySelector('.jobRecord__title a[href],a[aria-label="View Job"][href*="/jobs/"]');
  return {txt:(e.innerText||'').replace(/\n+/g,' ||| ').trim(),
          href:a?a.getAttribute('href'):'', links};
}))()"""

GURU_JOB_RE = re.compile(
    r"^(?:https?://(?:www\.)?guru\.com)?(?P<path>/jobs/[^/?#&]+/\d+)/?"
    r"(?:&SearchUrl=.*)?$", re.I
)


def canonical_guru_job_url(value):
    if not isinstance(value, str):
        return None
    m = GURU_JOB_RE.match(value.strip())
    return "https://www.guru.com" + m.group("path") if m else None

PPH_JS = r"""(()=>{
  const anchors=[...document.querySelectorAll('a[href*="/freelance-jobs/"]')];
  const seen=new Set(); const out=[];
  for(const a of anchors){
    let card=a;
    for(let i=0;i<6&&card;i++){ if((card.innerText||'').length>140) break; card=card.parentElement; }
    if(!card) continue;
    const t=(card.innerText||'').replace(/\n+/g,' ||| ').trim();
    if(t.length<120||t.length>1600) continue;
    const h=a.getAttribute('href')||'';
    if(seen.has(h)) continue; seen.add(h);
    out.push({href:h, txt:t});
  }
  return out;})()"""


def parse_guru(rows):
    """抽出买家花费/报价数等结构化字段（预算证据）。"""
    out = []
    for r in rows:
        t = r.get("txt", "")
        spent = re.search(r"([\d,]+)\s+Spent", t)
        quotes = re.search(r"(\d+)\s+Quotes Received", t)
        parts = [x.strip() for x in t.split("|||")]
        candidates = [r.get("href", "")] + list(r.get("links") or [])
        href = next((u for u in (canonical_guru_job_url(h) for h in candidates) if u), None)
        out.append({
            "href": href,
            "url_status": "available" if href else "invalid_job_detail_url",
            "title": parts[1] if len(parts) > 1 else "",
            "posted": parts[0] if parts else "",
            "budget": parts[2] if len(parts) > 2 else "",
            "buyer_spent": int(spent.group(1).replace(",", "")) if spent else 0,
            "quotes": int(quotes.group(1)) if quotes else None,
            "raw": t,
        })
    return out


def scrape_guru(tab, pages=13, skill=None, wait=6):
    rows = []
    for pg in range(1, pages + 1):
        if skill:
            url = (f"https://www.guru.com/d/jobs/skill/{skill}/" if pg == 1
                   else f"https://www.guru.com/d/jobs/skill/{skill}/pg/{pg}/")
        else:
            url = "https://www.guru.com/d/jobs/" if pg == 1 else f"https://www.guru.com/d/jobs/pg/{pg}/"
        tab.goto(url, wait=wait)
        got = tab.js(GURU_JS) or []
        rows.extend(got)
        print(f"guru pg{pg}: {len(got)}  cum={len(rows)}", file=sys.stderr)
        if not got:
            break
        time.sleep(1.5)
    return parse_guru(rows)


DEFAULT_PPH = ["", "?page=2", "?page=3", "/data", "/business", "/technology-programming"]


def scrape_pph(tab, paths=None, wait=7):
    rows = []
    for p in (paths or DEFAULT_PPH):
        tab.goto("https://www.peopleperhour.com/freelance-jobs" + p, wait=wait)
        got = tab.js(PPH_JS) or []
        rows.extend(got)
        print(f"pph {p or '/'}: {len(got)}  cum={len(rows)}", file=sys.stderr)
        time.sleep(1.5)
    # 去重
    seen, out = set(), []
    for r in rows:
        k = r.get("href", "") or r.get("txt", "")[:80]
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser(description="Guru / PeoplePerHour 付费任务采集")
    ap.add_argument("--guru-pages", type=int, default=0, help="Guru 拉几页（0=不拉，全量约 13）")
    ap.add_argument("--guru-skill", help="Guru 按技能 slug，如 data-entry")
    ap.add_argument("--pph-paths", nargs="*", help="PPH 路径列表（默认 6 个常用分类/分页）")
    ap.add_argument("--out", help="落盘目录")
    args = ap.parse_args()

    if not args.guru_pages and args.pph_paths is None and not args.guru_skill:
        ap.error("至少给 --guru-pages / --guru-skill / --pph-paths 之一")

    if args.out:
        os.makedirs(args.out, exist_ok=True)

    tab = Tab(wait_after_create=1)
    try:
        tab.enable()
        if args.guru_pages or args.guru_skill:
            g = scrape_guru(tab, pages=args.guru_pages or 13, skill=args.guru_skill)
            # 进度/汇总走 stderr，数据走 stdout —— 保证重定向拿到的是纯净 JSON
            print(f"GURU total {len(g)}", file=sys.stderr)
            if args.out:
                json.dump(g, open(os.path.join(args.out, "guru.json"), "w"), ensure_ascii=False)
            else:
                json.dump(g, sys.stdout, ensure_ascii=False)
        if args.pph_paths is not None:
            p = scrape_pph(tab, args.pph_paths or None)
            print(f"PPH total {len(p)}", file=sys.stderr)
            if args.out:
                json.dump(p, open(os.path.join(args.out, "pph.json"), "w"), ensure_ascii=False)
            else:
                json.dump(p, sys.stdout, ensure_ascii=False)
    finally:
        tab.close()  # 环境卫生


if __name__ == "__main__":
    main()
