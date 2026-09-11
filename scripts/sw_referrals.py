#!/usr/bin/env python3
"""Similarweb 入站来源榜采集（收银台反向玩法）：谁在把用户送到付款页。

用途：对托管收银台域名拉入站来源 = 过去 28 天真实产生付款流量的站点名单。
2026-08-08 观测基准：
  - checkout.stripe.com  968 站：头部是大厂 AI，长尾有 indie
  - lemonsqueezy.com     264 站：几乎全 indie 工具，信噪比最高，建议每月拉一次
  - buy.paddle.com        48 站：老牌桌面付费软件聚集地
注意：内嵌收银台（Stripe Elements / Paddle inline / LS overlay）不产生出站记录，
此榜只覆盖 hosted checkout 商户——查不到 ≠ 不赚钱（方法八原文的口径）。
也可用于单个竞品的入站来源体检（key=竞品域名）。

⚠️ 坑规避（2026-08-08 实战，全部踩过）：
1. 路由必须精确（见 REF_URL）。**猜错路由不报错**，只显示「输入查询以查看此报告」
   空状态页——本脚本检测到即报错退出，防止拿空数据当零结果。
2. 表格是虚拟列表：站点总数显示 N 但只渲染前 ~100 行。要更长尾用 --category
   按行业分片抓（行业 slug 看运行一次后的 industry_distribution，或 SKILL 文档）。
3. 表格 innerText 是**列式渲染**（先全部域名、再全部行业、再全球排名、再流量份额），
   行式解析会静默错位。本脚本按列块提取；份额列对齐是 best-effort，长度对不上时置空。
4. 「新发现/Trending」筛选 chip 点击后表格进入空状态（2026-08-08 观测）。
   别用 UI 筛选交互，一切筛选走 URL 参数。

输出：进度走 stderr；数据走 stdout（JSON）。

用法：
  python3 sw_referrals.py lemonsqueezy.com
  python3 sw_referrals.py checkout.stripe.com --out ./referrals
  python3 sw_referrals.py checkout.stripe.com \\
      --category "Computers_Electronics_and_Technology~Programming_and_Developer_Software"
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
    SimilarwebSourceError,
    activation_url,
    build_hash_url,
    require_matching_source,
    resolve_base_url,
    source_host,
)

REF_ROUTE = ("digitalsuite/websiteanalysis/referrals/*/999/28d?webSource=Total&"
             "selectedTab=incomingTraffic&key={key}")
REF_URL = build_hash_url("https://pro.similarweb.com", REF_ROUTE)

DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$", re.I
)


def parse_referrals(text):
    d = {}
    # 该值的可靠锚点是它下一行的「x% 的总流量占比」副标题；裸匹配会抓到
    # 「Last 28 days」的 28 或图表 Y 轴刻度的 0。锚不到就不输出（宁缺勿错）。
    m = re.search(r"^([\d.,]+[KMB]?)\s*\n[^\n]*(?:总流量占比|of total traffic)", text, re.M)
    if m:
        d["total_referral_visits"] = m.group(1)
    m = re.search(r"(?:域|Domains?)\s*\n\s*\((\d+)\)", text)
    if m:
        d["total_sites"] = int(m.group(1))

    # 行业分布（榜单头部的分布块：名/百分比交替）
    m = re.search(r"(?:行业分布|Industry [Dd]istribution)\s*\n([\s\S]{0,600}?)"
                  r"(?:话题分布|Topic|已选择|selected)", text)
    if m:
        lines = [l.strip() for l in m.group(1).splitlines() if l.strip()]
        names = [l for l in lines if not re.match(r"^[\d.]+%$", l)]
        vals = [l for l in lines if re.match(r"^[\d.]+%$", l)]
        d["industry_distribution"] = dict(zip(names, vals))

    # 列式表格：表头「域 (N) 行业 全球排名 流量份额」后依次是
    # 行号块(1..k) → 域名块 → 行业块 → 全球排名块(#... / -) → 份额块(x%)
    hdr = re.search(r"(?:域|Domains?)\s*\n\s*\(\d+\)\s*\n\s*(?:行业|Industry)\s*\n\s*"
                    r"(?:全球排名|Global [Rr]ank)\s*\n\s*(?:流量份额|Traffic [Ss]hare)\s*\n",
                    text)
    rows = []
    if hdr:
        lines = [l.strip() for l in text[hdr.end():].splitlines() if l.strip()]
        i = 0
        while i < len(lines) and re.match(r"^\d+$", lines[i]):  # 行号块
            i += 1
        # Keep placeholders as None until shares are aligned by original position.
        # Filtering Referral earlier would stop parsing at row 1 or shift every share.
        domain_slots = []
        while i < len(lines):
            cand = re.sub(r"\(\d+\)$", "", lines[i]).strip()  # 去掉 "(3)" 多链接后缀
            if cand == "Referral":  # SW 对无法归类来源的占位行
                domain_slots.append(None)
                i += 1
                continue
            if DOMAIN_RE.fullmatch(cand):
                domain_slots.append(cand)
                i += 1
            else:
                break
        # 份额块：从后续行里收集所有 x% 行，取与域名数等长的第一段连续 run
        shares = []
        j = i
        while j < len(lines) and len(shares) < len(domain_slots) + 5:
            if re.match(r"^[\d.]+%$", lines[j]):
                shares.append(lines[j])
            j += 1
        if len(shares) < len(domain_slots):
            shares = [None] * len(domain_slots)  # 对不齐就置空，不硬凑（坑 3）
        rows = [{"rank": k + 1, "domain": dom, "share": shares[k] if k < len(shares) else None}
                for k, dom in enumerate(domain_slots) if dom and DOMAIN_RE.fullmatch(dom)]
    d["rows"] = rows
    return d


def build_url(key, category=None, base_url=None):
    selected_base = resolve_base_url(base_url)
    route = REF_ROUTE.format(key=urllib.parse.quote(key))
    if category:
        route += "&referralsCategory=" + urllib.parse.quote(category)
    return build_hash_url(selected_base, route)


def collect(tab, key, category=None, wait=50, base_url=None):
    selected_base = resolve_base_url(base_url)
    url = build_url(key, category=category, base_url=selected_base)
    tab.goto("about:blank", wait=1.5)  # 同 SPA 组件复用风险，强制整页重载
    tab.goto(url, wait=3)
    hit = tab.wait_text(["外链站点", "推介访问量", "Incoming Traffic", "Referring",
                         "输入查询", "Enter a"], timeout=wait, settle=4)
    text = tab.js("document.body ? document.body.innerText : ''", timeout=30) or ""
    final_url = tab.js("location.href", timeout=20)
    require_matching_source(final_url, selected_base)
    # 坑 1：路由错误/未识别 key 的空状态页
    if "输入查询以查看此报告" in text or "Enter a query" in text:
        raise RuntimeError(
            f"SW 显示空状态页（路由或 key 未被识别）：{key}"
            "——检查 REF_URL 是否仍有效（哈希路由会随版本变），"
            "可先开 overview 页从左侧导航链接提取当前 referrals 路由")
    if not hit:
        raise RuntimeError(f"渲染超时：{key}")
    parsed = parse_referrals(text)
    parsed.update(
        {
            "url": url,
            "final_url": final_url,
            "source_base_url": selected_base,
            "source_host": source_host(selected_base),
        }
    )
    return parsed, text


def main():
    ap = argparse.ArgumentParser(description="Similarweb 入站来源榜采集")
    ap.add_argument("domain", help="目标域名，如 lemonsqueezy.com / checkout.stripe.com")
    ap.add_argument("--category", action="append", default=[],
                    help="行业分片 slug（可重复），如 Finance~Banking_Credit_and_Lending")
    ap.add_argument("--out", help="落盘目录")
    ap.add_argument("--wait", type=int, default=50, help="渲染等待上限秒数（默认 50）")
    ap.add_argument("--base-url", help="Similarweb UI 来源：官方站或 https://sim.3ue.co")
    ap.add_argument("--min-delay", type=float, default=DEFAULT_MIN_DELAY_SECONDS)
    ap.add_argument("--max-delay", type=float, default=DEFAULT_MAX_DELAY_SECONDS)
    args = ap.parse_args()
    base_url = resolve_base_url(args.base_url)
    validate_delay_range(args.min_delay, args.max_delay)

    tab = Tab(activation_url(base_url), wait_after_create=8)
    out = {
        "key": args.domain,
        "fetched": time.strftime("%Y-%m-%d"),
        "source_base_url": base_url,
        "source_host": source_host(base_url),
        "slices": [],
    }
    try:
        tab.enable()
        categories = [None] + args.category
        for index, cat in enumerate(categories):
            label = cat or "ALL"
            try:
                d, raw = collect(
                    tab,
                    args.domain,
                    category=cat,
                    wait=args.wait,
                    base_url=base_url,
                )
            except (RuntimeError, SimilarwebSourceError) as e:
                print(f"FAIL [{label}] {e}", file=sys.stderr)
                out["slices"].append({"category": label, "error": str(e)})
                break
            d["category"] = label
            out["slices"].append(d)
            print(f"OK [{label}] sites={d.get('total_sites')} "
                  f"captured_rows={len(d.get('rows', []))}", file=sys.stderr)
            if d.get("total_sites") and len(d.get("rows", [])) < d["total_sites"]:
                print(f"  虚拟列表只渲染了前 {len(d['rows'])}/{d['total_sites']} 行，"
                      "更长尾用 --category 分片（坑 2）", file=sys.stderr)
            if index + 1 < len(categories):
                delay = human_pause(args.min_delay, args.max_delay)
                print(f"human pacing delay={delay:.3f}s", file=sys.stderr)
    finally:
        tab.close()  # 环境卫生：关掉自建 tab

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        safe = re.sub(r"[^\w]+", "_", args.domain).strip("_")
        path = os.path.join(args.out, f"{safe}_referrals.json")
        json.dump(out, open(path, "w"), ensure_ascii=False, indent=1)
        print(f"saved -> {path}", file=sys.stderr)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 75 if any("error" in row for row in out["slices"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
