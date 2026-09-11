#!/usr/bin/env python3
"""Similarweb 关键词概览页采集：单词的 月量/SW-KD/CPC/零点击/SERP成分/头部网站。

与 sw_keywords.py 的分工：
- sw_keywords.py（Keyword Generator）：判词族盘子——总量 + 构成抽验
- 本脚本（关键词概览页 overview_2）：判单词能不能打——月量、SW 难度、CPC、
  SERP 成分、头部占位者。与哥飞 KD（kd.py）互补：KD 看盘面，这里看体量。

⚠️ 坑规避（2026-08-08 实战，全部踩过）：
1. **SPA 哈希导航换词不刷新「规模」组件**（KD/CPC 组件会刷新）——连续换词批查时
   所有词的月量都是第一个词的值，且无任何报错。本脚本每个词前先导航 about:blank
   强制整页重载。这是静默数据污染，别省这 2 秒。
2. 极小词「规模」区块为空或 '-'：**无数据 ≠ 零量**，输出记 no_data=True，
   判读按 <50/月处理并要求第二数据源复核（见 references/data-pitfalls.md 第 3 节）。
3. 页面里「规模」出现两次（概况区 + 动态趋势区，数值不同）——必须锚定「概况」
   区块取第一组，裸搜「规模」会随机拿错。
4. 「关键词创意」相关词表是列式渲染（先所有词名再所有数值），行式解析会静默错位，
   本脚本不碰它；要词族用 sw_keywords.py。
5. 中文界面标签实测（规模/点击量/零点击搜索/有机搜索难度/付费流量竞争/费用范围）；
   英文标签是推断的兜底、未实测。解析失败会把 raw 文本落盘供人工核对，不静默丢词。

输出：进度走 stderr；数据走 stdout（JSON 数组），--out 时每词另存一个 json。

用法：
  python3 sw_overview.py "funeral program template" "place card maker"
  python3 sw_overview.py --file words.txt --out ./sw_overview
"""
import argparse
import json
import os
import re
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

ROUTE = ("digitalsuite/acquisition/keyword/organic/search/999/28d/"
         "overview_2?keyword={kw}")
URL = build_hash_url("https://pro.similarweb.com", ROUTE)

NUM = r"([\d.,]+[KMB]?|-)"
DOMAIN_RE = re.compile(r"^[\w-]+(\.[\w-]+)*\.[a-z]{2,}(/\S*)?$", re.I)


def parse_overview(text):
    """从渲染后的 innerText 提取概况指标。中文标签实测；英文为未实测兜底。"""
    d = {}

    # 坑 3：锚定「概况」区块，取其后的第一组 规模/点击量（动态趋势区有同名字段）
    m = re.search(
        r"(?:概况|Overview)[\s\S]{0,220}?(?:规模|Volume)\s*\n\s*" + NUM +
        r"\s*\n\s*(?:点击量|Clicks)\s*\n\s*" + NUM, text)
    if m:
        d["volume"] = None if m.group(1) == "-" else m.group(1)
        d["clicks"] = None if m.group(2) == "-" else m.group(2)

    m = re.search(r"(?:零点击搜索|Zero[- ]?[Cc]licks? [Ss]earches?)\s*\n\s*([\d.]+%|-)", text)
    if m and m.group(1) != "-":
        d["zero_click"] = m.group(1)

    m = re.search(r"(?:有机搜索难度|Organic (?:Search )?Difficulty)\s*\n\s*(\d+)\s*-\s*(\w+)", text)
    if m:
        d["sw_kd"] = int(m.group(1))
        d["sw_kd_label"] = m.group(2)

    m = re.search(r"(?:付费流量竞争|Paid (?:Traffic )?Competition)\s*\n\s*(\d+)\s*-\s*(\w+)", text)
    if m:
        d["paid_competition"] = int(m.group(1))

    # 中文界面此处文案为「点击点击费用范围」（就是这么写的），匹配子串「费用范围」
    m = re.search(r"(?:费用范围|CPC [Rr]ange)\s*\n\s*(\$[\d.]+\s*-\s*\$[\d.]+|-)", text)
    if m and m.group(1) != "-":
        d["cpc_range"] = m.group(1)

    m = re.search(r"(?:总花费|Total [Ss]pend)\s*(\$\S+(?:\s*-\s*\$\S+)?)", text)
    if m:
        d["total_spend"] = m.group(1)

    # SERP 成分：名/值交替行，读到下一个区块标题为止
    m = re.search(r"(?:SERP\s*成分|SERP [Cc]omposition)\s*\n([\s\S]{0,400}?)"
                  r"(?:动态趋势|有机搜索难度|Trends? [Oo]ver|Organic)", text)
    if m:
        lines = [l.strip() for l in m.group(1).splitlines() if l.strip()]
        mix, i = {}, 0
        while i + 1 < len(lines):
            name, val = lines[i], lines[i + 1]
            if re.match(r"^\d+%$", val):
                mix[name] = val
                i += 2
            elif val == "-":
                i += 2
            else:
                i += 1
        if mix:
            d["serp_mix"] = mix

    # 头部网站 / 热门网址
    m = re.search(r"(?:热门网站|Top [Ww]ebsites)\s*\n\s*(?:点击量|Clicks)\s*\n\s*"
                  r"(?:有机 vs 付费|Organic vs\.? [Pp]aid)\s*\n((?:[^\n]+\n){1,12}?)"
                  r"(?:热门网址|Top URLs)", text)
    if m:
        d["top_sites"] = [l.strip() for l in m.group(1).splitlines()
                          if DOMAIN_RE.match(l.strip())][:5]
    m = re.search(r"(?:热门网址|Top URLs)\s*\n\s*(?:点击量|Clicks)\s*\n\s*"
                  r"(?:有机 vs 付费|Organic vs\.? [Pp]aid)\s*\n((?:[^\n]+\n){1,12}?)"
                  r"(?:查看 SERP|View SERP|查看页面)", text)
    if m:
        d["top_urls"] = [l.strip() for l in m.group(1).splitlines()
                         if DOMAIN_RE.match(l.strip())][:5]

    return d


def build_url(kw, base_url=None):
    return build_hash_url(resolve_base_url(base_url), ROUTE.format(kw=urllib.parse.quote(kw)))


def collect(tab, kw, wait=45, base_url=None):
    # 坑 1：先 about:blank 强制整页重载，防「规模」组件保留上一个词的值
    tab.goto("about:blank", wait=1.5)
    selected_base = resolve_base_url(base_url)
    url = build_url(kw, selected_base)
    tab.goto(url, wait=3)
    hit = tab.wait_text(["规模", "Volume"], timeout=wait, settle=3)

    text = tab.js("document.body ? document.body.innerText : ''", timeout=30) or ""
    final_url = tab.js("location.href", timeout=20)
    require_matching_source(final_url, selected_base)
    d = parse_overview(text)
    d["keyword"] = kw
    d["url"] = url
    d["final_url"] = final_url
    d["source_base_url"] = selected_base
    d["source_host"] = source_host(selected_base)
    d["status"] = "rendered" if hit else "timeout_or_unrecognized"
    # 坑 2：无数据 ≠ 零量
    d["no_data"] = "volume" not in d or d.get("volume") is None
    if d["no_data"]:
        d["reading_hint"] = "SW 未取到量：按 <50/月 处理，需第二数据源复核；不是零量"
    d["_raw_ok"] = bool(d.get("volume") or d.get("sw_kd"))
    return d, text


def main():
    ap = argparse.ArgumentParser(description="Similarweb 关键词概览页采集")
    ap.add_argument("keywords", nargs="*", help="关键词")
    ap.add_argument("--file", help="关键词文件，每行一个")
    ap.add_argument("--out", help="落盘目录（每词一个 json；解析失败落 raw txt）")
    ap.add_argument("--wait", type=int, default=45, help="渲染等待上限秒数（默认 45）")
    ap.add_argument("--base-url", help="Similarweb UI 来源：官方站或 https://sim.3ue.co")
    ap.add_argument("--min-delay", type=float, default=DEFAULT_MIN_DELAY_SECONDS)
    ap.add_argument("--max-delay", type=float, default=DEFAULT_MAX_DELAY_SECONDS)
    args = ap.parse_args()
    base_url = resolve_base_url(args.base_url)
    validate_delay_range(args.min_delay, args.max_delay)

    words = list(args.keywords)
    if args.file:
        words += [ln.strip() for ln in open(args.file) if ln.strip() and not ln.startswith("#")]
    if not words:
        ap.error("给出关键词或 --file")
    if args.out:
        os.makedirs(args.out, exist_ok=True)

    tab = Tab(activation_url(base_url), wait_after_create=8)
    results = []
    try:
        tab.enable()
        for index, kw in enumerate(words):
            d, raw = collect(tab, kw, wait=args.wait, base_url=base_url)
            results.append(d)
            flag = " ⚠️no_data(≠零量,需复核)" if d["no_data"] else ""
            print(f"{kw:36s} vol={d.get('volume')} sw_kd={d.get('sw_kd')} "
                  f"cpc={d.get('cpc_range')}{flag}", file=sys.stderr)
            if args.out:
                safe = re.sub(r"[^\w]+", "_", kw).strip("_")
                json.dump(d, open(os.path.join(args.out, safe + ".json"), "w"),
                          ensure_ascii=False, indent=1)
                if not d["_raw_ok"]:  # 坑 5：解析失败落盘 raw 供人工核对
                    open(os.path.join(args.out, safe + ".raw.txt"), "w").write(raw[:8000])
            if d["status"] == "timeout_or_unrecognized":
                raise SystemExit(f"Similarweb report stopped after first unrecognized body: {kw}")
            if index + 1 < len(words):
                delay = human_pause(args.min_delay, args.max_delay)
                print(f"human pacing delay={delay:.3f}s", file=sys.stderr)
    finally:
        tab.close()  # 环境卫生：关掉自建 tab

    print(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
