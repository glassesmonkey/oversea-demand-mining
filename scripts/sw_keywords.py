#!/usr/bin/env python3
"""Similarweb Keyword Generator 词量采集（复用真实 Chrome 登录态，后台标签页）。

⚠️ 坑规避（本轮实战，全部踩过）：
1. 裸 POST /api/KeywordGenerator/google/suggest 已被 CloudFront **永久封锁**
   （retry-after: 2147483647）。别再试，账号没坏、是请求模式被封。
2. CDP Network 域抓包在「导航过程中」会丢事件（send() 等 id 时吞掉 responseReceived），
   跑十分钟一条都拿不到。→ 改为**导航 UI 页 + 读渲染后 DOM**，稳定。
3. 表格是虚拟滚动，逐词行只能抓到当前视口那批。→ 判断以「词族总量 + 构成抽验」为准，
   不强求逐词月量。
4. 偶发限流返回 0 条：退避重试一次；再为 0 视为词族真实无量。
5. 页面是 hash 路由 SPA，渲染时长波动大（8-30s）→ 用 wait_text 轮询标记文本，
   命中即读，不再固定等 28s。
6. **SPA 哈希导航换词不一定刷新所有数据组件**（2026-08-08 在关键词概览页实锤：
   「规模」组件不刷新而 KD/CPC 刷新，批查 17 词全部返回第一个词的月量且无报错）。
   同一 SPA，本脚本每个种子词前先导航 about:blank 强制整页重载——静默数据污染
   比慢 2 秒危险得多，别省这一步。

输出：{kw, meta:{phraseCount,totalTraffic}, rows:[[词,...]]}
**构成抽验**：默认打印前 N 个词，用于人眼判断词族是否被多义词污染
（如 tech pack→backpack/modpack、rota→rotation matrix）。见 references/data-pitfalls.md。

用法：
  python3 sw_keywords.py "tech pack template" "overtime calculator"
  python3 sw_keywords.py --file seeds.txt --out ./sw --sample 15
"""
import argparse
import json
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp import Tab
from human_pacing import (
    DEFAULT_MAX_DELAY_SECONDS,
    DEFAULT_MIN_DELAY_SECONDS,
    human_pause,
    validate_delay_range,
)
from similarweb_source import (
    activation_url,
    build_hash_url,
    require_matching_source,
    resolve_base_url,
    source_host,
)

ROUTE = ("digitalsuite/acquisition/findkeywords/keyword-generator-tool/999/28d?"
         "searchEngine=google&keyword={kw}&webSource=Total&isWWW=*&tab=phraseMatch")
BASE = build_hash_url("https://pro.similarweb.com", ROUTE)

# 读渲染后 DOM：当前表是列式 DOM；每个 .swTable-keywordCell 自身就是一个词。
# 不能向上爬到含多行的祖先，否则会 43 次命中同一个整列容器并被 seen 覆盖成 1 行。
EXTRACT = r"""(()=>{
  const cells=[...document.querySelectorAll('.swTable-keywordCell')];
  const keywordCells=cells.map(c=>(c.innerText||'').trim()).filter(Boolean);
  const body=document.body.innerText||'';
  const phrase=(body.match(/语句匹配\((\d+)\)/)||body.match(/Phrase match\s*\((\d+)\)/i)||[])[1]||null;
  let tot=null;
  const mz=body.match(/([\d.,]+M?)\s*\|?\s*(?:关键词总流量|Total keyword traffic)/i);
  if(mz) tot=mz[1];
  else if(/关键词总流量|Total keyword traffic/i.test(body)){
    tot=body.split(/关键词总流量|Total keyword traffic/i)[0].trim().split(/\s+/).pop();
  }
  return {keywordCells, phraseCount:phrase, totalTraffic:tot};
})()"""


def parse_keyword_snapshot(snapshot):
    """Normalize one rendered viewport without depending on column ancestors."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    seen = set()
    rows = []
    for value in snapshot.get("keywordCells") or []:
        keyword = str(value).strip()
        if not keyword or "\n" in keyword or keyword in seen:
            continue
        seen.add(keyword)
        rows.append([keyword])
    return {
        "rows": rows,
        "phraseCount": snapshot.get("phraseCount"),
        "totalTraffic": snapshot.get("totalTraffic"),
    }


def build_url(kw, base_url=None):
    return build_hash_url(resolve_base_url(base_url), ROUTE.format(kw=urllib.parse.quote(kw)))


def collect_seed(tab, kw, wait=40, scrolls=9, retry_on_empty=False, base_url=None):
    # 坑 6：先 about:blank 强制整页重载，防哈希导航复用旧组件数据（静默污染）
    tab.goto("about:blank", wait=1.5)
    selected_base = resolve_base_url(base_url)
    url = build_url(kw, selected_base)
    tab.goto(url, wait=3)
    # 坑 5：轮询标记文本（含空态标记，避免空词族傻等到超时）
    tab.wait_text(["语句匹配", "Phrase match", "没有结果", "No results"],
                  timeout=wait, settle=3)
    seen, meta = {}, {}
    for _ in range(scrolls):
        d = parse_keyword_snapshot(tab.js(EXTRACT) or {})
        if isinstance(d, dict):
            meta = {"phraseCount": d.get("phraseCount"), "totalTraffic": d.get("totalTraffic")}
            for r in d.get("rows", []):
                if r:
                    seen[r[0]] = r
        # 虚拟滚动：滚窗口 + 滚内部滚动容器
        tab.js("window.scrollBy(0,900);"
               "document.querySelectorAll('.swTable-scrollable,[class*=scroll]')"
               ".forEach(e=>e.scrollTop+=900);")
        time.sleep(1.6)

    # 坑 4：0 条时退避重试一次；再为 0 = 真实无量
    if retry_on_empty and not meta.get("totalTraffic") and not seen:
        print(f"  [{kw}] 空结果，15s 后重试一次（限流 or 真实无量）", file=sys.stderr)
        delay = human_pause(DEFAULT_MIN_DELAY_SECONDS, DEFAULT_MAX_DELAY_SECONDS)
        print(f"  [{kw}] human pacing retry delay={delay:.3f}s", file=sys.stderr)
        return collect_seed(
            tab,
            kw,
            wait=wait,
            scrolls=scrolls,
            retry_on_empty=False,
            base_url=selected_base,
        )

    final_url = tab.js("location.href", timeout=20)
    require_matching_source(final_url, selected_base)
    return {
        "kw": kw,
        "meta": meta,
        "rows": list(seen.values()),
        "url": url,
        "final_url": final_url,
        "source_base_url": selected_base,
        "source_host": source_host(selected_base),
    }


def main():
    ap = argparse.ArgumentParser(description="Similarweb Keyword Generator 词量采集")
    ap.add_argument("seeds", nargs="*", help="种子词")
    ap.add_argument("--file", help="种子词文件，每行一个")
    ap.add_argument("--out", help="落盘目录（每种子一个 json）")
    ap.add_argument("--sample", type=int, default=10,
                    help="构成抽验：打印前 N 个词用于判污染（默认 10，0 关闭）")
    ap.add_argument("--wait", type=int, default=40,
                    help="渲染等待上限秒数（轮询标记文本，命中即继续；默认 40）")
    ap.add_argument("--base-url", help="Similarweb UI 来源：官方站或 https://sim.3ue.co")
    ap.add_argument("--min-delay", type=float, default=DEFAULT_MIN_DELAY_SECONDS)
    ap.add_argument("--max-delay", type=float, default=DEFAULT_MAX_DELAY_SECONDS)
    ap.add_argument("--retry-empty", action="store_true",
                    help="空结果时按同一 35–55 秒节奏仅重试一次；默认直接保留空结果")
    args = ap.parse_args()
    base_url = resolve_base_url(args.base_url)
    validate_delay_range(args.min_delay, args.max_delay)

    seeds = list(args.seeds)
    if args.file:
        seeds += [ln.strip() for ln in open(args.file) if ln.strip() and not ln.startswith("#")]
    if not seeds:
        ap.error("给出种子词或 --file")

    if args.out:
        os.makedirs(args.out, exist_ok=True)

    tab = Tab(activation_url(base_url), wait_after_create=11)
    try:
        tab.enable()
        for index, kw in enumerate(seeds):
            path = os.path.join(args.out, kw.replace(" ", "_") + ".json") if args.out else None
            if path and os.path.exists(path):
                print(f"skip {kw}（已存在）", file=sys.stderr)
                continue
            d = collect_seed(
                tab,
                kw,
                wait=args.wait,
                retry_on_empty=args.retry_empty,
                base_url=base_url,
            )
            m = d["meta"]
            print(f"{kw:34s} phrase={m.get('phraseCount')} totalTraffic={m.get('totalTraffic')} "
                  f"captured={len(d['rows'])}")
            if args.sample and d["rows"]:
                # 摊平取前 N 个词做构成抽验（判是否被多义词撑大总量）
                flat = []
                for r in d["rows"]:
                    flat.extend(r)
                print("  构成抽验（判是否被多义词污染）: " + " | ".join(flat[: args.sample]))
            if path:
                json.dump(d, open(path, "w"), ensure_ascii=False)
            if index + 1 < len(seeds):
                delay = human_pause(args.min_delay, args.max_delay)
                print(f"human pacing delay={delay:.3f}s", file=sys.stderr)
    finally:
        tab.close()  # 环境卫生：关掉自建 tab


if __name__ == "__main__":
    main()
