#!/usr/bin/env python3
"""从 AdSense CSV 导出算出**自己的**收入基准，供 revenue_model.py 用。

为什么必须有这一步：RPM 不是行业常数。同一批站实测跨度 $1.44–$7.80（5.4 倍），
主因是流量**地理**而非品类。拿外部行业均值估收入 = 系统性误判。
（见 references/revenue-estimation.md 第 3、7 节）

导出方法：AdSense → 报告 → Sites（按站点）→ 选时间范围 → 下载 CSV。
需要的列：Site / Estimated earnings / Page views / Page RPM
（中文界面为：网站 / 估算收入 / 网页浏览量 / 网页每千次展示收入）

用法：
  python3 calibrate_adsense.py ~/Downloads/report.csv
  python3 calibrate_adsense.py report.csv --json          # 供脚本消费
  python3 calibrate_adsense.py report.csv --min-pv 500    # 过滤噪声小站
"""
import argparse
import csv
import json
import statistics
import sys

# 列名候选（英文 / 中文界面）
COLS = {
    "site": ["site", "网站", "站点"],
    "earnings": ["estimated earnings (usd)", "estimated earnings", "估算收入"],
    "pv": ["page views", "网页浏览量"],
    "rpm": ["page rpm (usd)", "page rpm", "网页每千次展示收入"],
    "ecpm": ["impression rpm (usd)", "impression rpm", "每千次展示收入"],
    "clicks": ["clicks", "点击次数"],
    "impressions": ["impressions", "展示次数"],
}


def _pick(header, keys):
    low = {h.strip().lower(): h for h in header}
    for k in keys:
        if k in low:
            return low[k]
    return None


def _num(v):
    if v is None:
        return 0.0
    s = str(v).strip().replace(",", "").replace("$", "").replace("US$", "")
    if not s or s == "-":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def load(path, min_pv=0):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise SystemExit("CSV 为空")
    header = list(rows[0].keys())
    cmap = {k: _pick(header, v) for k, v in COLS.items()}
    if not cmap["site"] or not cmap["earnings"] or not cmap["pv"]:
        raise SystemExit(f"缺少必要列。表头={header}\n需要 Site / Estimated earnings / Page views")

    out = []
    for r in rows:
        site = (r.get(cmap["site"]) or "").strip()
        if not site:
            continue
        pv = _num(r.get(cmap["pv"]))
        earn = _num(r.get(cmap["earnings"]))
        if pv < min_pv:
            continue
        rpm = _num(r.get(cmap["rpm"])) if cmap["rpm"] else 0.0
        if not rpm and pv:
            rpm = earn / pv * 1000
        imp = _num(r.get(cmap["impressions"])) if cmap["impressions"] else 0.0
        ecpm = _num(r.get(cmap["ecpm"])) if cmap["ecpm"] else 0.0
        if not ecpm and imp:
            ecpm = earn / imp * 1000
        out.append({
            "site": site, "earnings": earn, "pv": pv, "rpm": round(rpm, 2),
            "impressions": imp, "ecpm": round(ecpm, 2),
            # 两个独立杠杆：ECPM(地理/竞价) × 展示每PV(页面广告位设计) = Page RPM
            "imp_per_pv": round(imp / pv, 2) if pv else 0.0,
            "clicks": _num(r.get(cmap["clicks"])) if cmap["clicks"] else None,
        })
    return sorted(out, key=lambda x: -x["earnings"])


def upside(rows, target_imp_per_pv):
    """把展示/PV 提到 target 后的增量（ECPM 不变）。这是零新增流量的存量收益。"""
    items = []
    for r in rows:
        if r["pv"] < 100 or r["ecpm"] <= 0 or r["imp_per_pv"] >= target_imp_per_pv:
            continue
        now = r["earnings"]
        after = r["pv"] * r["ecpm"] * target_imp_per_pv / 1000
        items.append({"site": r["site"], "imp_per_pv": r["imp_per_pv"], "ecpm": r["ecpm"],
                      "now": round(now, 2), "after": round(after, 2),
                      "delta": round(after - now, 2)})
    return sorted(items, key=lambda x: -x["delta"])


def summarize(rows):
    earning = [r for r in rows if r["earnings"] > 0]
    pvs = sum(r["pv"] for r in rows)
    tot = sum(r["earnings"] for r in rows)
    rpms = sorted(r["rpm"] for r in earning if r["rpm"] > 0)
    ecpms = sorted(r["ecpm"] for r in earning if r["ecpm"] > 0)
    ipvs = sorted(r["imp_per_pv"] for r in earning if r["imp_per_pv"] > 0)
    earns = sorted(r["earnings"] for r in earning)

    def pct(seq, p):
        if not seq:
            return 0.0
        k = max(0, min(len(seq) - 1, int(round((len(seq) - 1) * p))))
        return seq[k]

    return {
        "sites_total": len(rows),
        "sites_earning": len(earning),
        "total_earnings": round(tot, 2),
        "total_pv": int(pvs),
        "blended_rpm": round(tot / pvs * 1000, 2) if pvs else 0,
        "rpm_min": rpms[0] if rpms else 0,
        "rpm_max": rpms[-1] if rpms else 0,
        "rpm_median": round(statistics.median(rpms), 2) if rpms else 0,
        "rpm_spread_x": round(rpms[-1] / rpms[0], 1) if rpms and rpms[0] else 0,
        # 拆开的两个杠杆（哥飞口径）：Page RPM = ECPM × 展示/PV
        "ecpm_min": ecpms[0] if ecpms else 0,
        "ecpm_max": ecpms[-1] if ecpms else 0,
        "ecpm_median": round(statistics.median(ecpms), 2) if ecpms else 0,
        "imp_per_pv_min": ipvs[0] if ipvs else 0,
        "imp_per_pv_max": ipvs[-1] if ipvs else 0,
        "imp_per_pv_median": round(statistics.median(ipvs), 2) if ipvs else 0,
        "earn_p50": round(pct(earns, 0.50), 2),
        "earn_p75": round(pct(earns, 0.75), 2),
        "earn_p90": round(pct(earns, 0.90), 2),
        "earn_max": round(earns[-1], 2) if earns else 0,
    }


def main():
    ap = argparse.ArgumentParser(description="从 AdSense CSV 算自有 RPM / 收入分位基准")
    ap.add_argument("csv_path", help="AdSense 按站点导出的 CSV")
    ap.add_argument("--min-pv", type=float, default=0, help="过滤 PV 低于此值的站（默认 0）")
    ap.add_argument("--upside", action="store_true",
                    help="额外输出「广告位提到目标密度」的存量收益，用于新站 vs 改现有站的"
                         "机会成本对照（默认关闭——本 skill 的本职是出系数，不是做站点优化）")
    ap.add_argument("--target-imp-per-pv", type=float, default=2.5,
                    help="--upside 的目标展示/PV（默认 2.5）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rows = load(args.csv_path, args.min_pv)
    s = summarize(rows)
    ups = upside(rows, args.target_imp_per_pv) if args.upside else []

    if args.json:
        json.dump({"summary": s, "sites": rows, "ad_density_upside": ups},
                  sys.stdout, ensure_ascii=False, indent=1)
        print()
        return

    # Page RPM = ECPM × 展示/PV，两列分开看才知道钱丢在哪一环
    print(f"{'站点':<28}{'收入':>9}{'PV':>9}{'RPM':>7}{'ECPM':>7}{'展示/PV':>9}")
    for r in rows:
        if r["earnings"] <= 0 and r["pv"] < 10:
            continue
        flag = " ⚠️" if 0 < r["imp_per_pv"] < 1.5 and r["pv"] >= 100 else ""
        print(f"{r['site'][:26]:<28}{r['earnings']:>9.2f}{r['pv']:>9,.0f}"
              f"{r['rpm']:>7.2f}{r['ecpm']:>7.2f}{r['imp_per_pv']:>9.2f}{flag}")

    print(f"\n{'—'*62}")
    print(f"组合合计      : ${s['total_earnings']:,.2f} / {s['total_pv']:,} PV"
          f" / 混合 RPM ${s['blended_rpm']}")
    print(f"在营站点      : {s['sites_earning']} 个（CSV 共 {s['sites_total']} 行）")
    print(f"ECPM 分布     : ${s['ecpm_min']} – ${s['ecpm_max']}（中位 ${s['ecpm_median']}）"
          f"   ← 地理/竞价决定，换品类才动得了")
    print(f"展示/PV 分布  : {s['imp_per_pv_min']} – {s['imp_per_pv_max']}"
          f"（中位 {s['imp_per_pv_median']}）   ← 页面广告位设计，今天就能改")
    print(f"Page RPM 分布 : ${s['rpm_min']} – ${s['rpm_max']}"
          f"（中位 ${s['rpm_median']}，跨度 {s['rpm_spread_x']}x）")
    print(f"单站收入分位  : P50 ${s['earn_p50']} | P75 ${s['earn_p75']} "
          f"| P90 ${s['earn_p90']} | 最高 ${s['earn_max']}")

    if ups:
        tot = sum(x["delta"] for x in ups)
        print(f"\n零新增流量的存量收益（展示/PV 提到 {args.target_imp_per_pv}）：")
        print(f"  {'站点':<26}{'现展示/PV':>10}{'ECPM':>7}{'现在':>9}{'优化后':>9}{'增量':>9}")
        for x in ups:
            print(f"  {x['site'][:24]:<26}{x['imp_per_pv']:>10.2f}{x['ecpm']:>7.2f}"
                  f"{x['now']:>9.2f}{x['after']:>9.2f}{x['delta']:>+9.2f}")
        pct = tot / s["total_earnings"] * 100 if s["total_earnings"] else 0
        print(f"  {'合计':<26}{'':>10}{'':>7}{'':>9}{'':>9}{tot:>+9.2f}  ({pct:+.0f}%)")

    print("\n拿这些数去用：", file=sys.stderr)
    print(f"  revenue_model.py --ecpm {s['ecpm_median']} --imp-per-pv {s['imp_per_pv_median']} ...",
          file=sys.stderr)
    print(f"  revenue_model.py --ecpm {s['ecpm_min']}-{s['ecpm_max']} "
          f"--imp-per-pv {s['imp_per_pv_min']}-{s['imp_per_pv_max']} ...", file=sys.stderr)
    print("  新候选的收入预期，对照上面的分位数看落在第几档。", file=sys.stderr)
    if s["rpm_spread_x"] >= 2:
        print(f"\n⚠️ RPM 跨度 {s['rpm_spread_x']}x —— 但别归因给地理就完事："
              f"先看 ECPM 和展示/PV 哪个是主因（见 revenue-estimation.md 第 3 节）", file=sys.stderr)
    if ups:
        print(f"⚠️ 有 {len(ups)} 个站广告位密度低于 {args.target_imp_per_pv}。"
              f"加广告位可能小幅拉低 ECPM，且需守 AdSense 政策与 CWV，先小步测。", file=sys.stderr)


if __name__ == "__main__":
    main()
