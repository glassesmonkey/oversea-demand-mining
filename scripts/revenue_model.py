#!/usr/bin/env python3
"""AdSense 收入量级估算（哥飞口径）：UV → PV → 广告展示 → 收入。

    月收入 = 月UV × (PV/UV) × (展示/PV) × ECPM / 1000
    等价于  月广告展示 × ECPM / 1000

⚠️ 为什么用 ECPM 而不是 Page RPM：
   Page RPM = ECPM × 展示/PV —— 它把两个**独立且各自可优化**的杠杆糊在一起：
     · ECPM   ← 由流量**地理**和**广告主竞价**决定（换品类/换国家才动得了）
     · 展示/PV ← 由**你的页面广告位设计**决定（今天就能改）
   实测印证（本机 10 站，等式逐行精确成立）：
     geometrydashjp  ECPM $2.56 × 展示/PV 3.04 = RPM $7.80
     blockblastgame  ECPM $7.20 × 展示/PV 0.73 = RPM $5.27  ← 流量最贵但广告位最少
   只看 Page RPM 会得出"日本流量值钱"的错误归因，实际是广告位密度差异。

⚠️ 输入必须是**可捕获点击/UV**，不是词族总流量。三个数的区别见
   references/revenue-estimation.md 第 1 节。

⚠️ 捕获率口径近似：CTR 曲线来自 GSC（点击÷自身曝光），套到 SW「点击量」
   （占该词全部点击比）时分母不同。输出当**量级区间**用，不当点估值。

哥飞基准锚点：日UV 1000 × ECPM $1 × PV/UV 1 × 展示/PV 1 = **月 $30**。
心算时以此为基数按倍数缩放。

用法：
  # A. 从关键词点击估（SEO 链路）
  revenue_model.py --clicks 4700 --rank 2-3 --ecpm 3-5 --pv-per-uv 2 --imp-per-pv 2-3

  # B. 从日 UV 估（哥飞原味，用于体检已知站）
  revenue_model.py --daily-uv 60000 --ecpm 2.5 --pv-per-uv 2.36 --imp-per-pv 2

  # C. 已知 Page RPM 的快捷式（会掩盖两个杠杆，不推荐）
  revenue_model.py --clicks 4700 --rank 2-3 --rpm 4-8

  # D. 管道吃 sw_overview.py
  sw_overview.py "kw" | revenue_model.py --rank 2-3 --ecpm 3-5 --pv-per-uv 2 --imp-per-pv 2
"""
import argparse
import json
import re
import sys

# 实测 CTR 曲线（GSC，2026-08）。会过期——重算见 revenue-estimation.md 第 4 节。
CTR_CURVE = {
    "1":    (0.28, 0.40),
    "2-3":  (0.20, 0.31),
    "3-5":  (0.12, 0.23),
    "6-7":  (0.07, 0.10),
    "8-10": (0.005, 0.05),
}
DEFAULT_PV_PER_UV = (1.3, 2.4)    # 实测本机组合区间
DEFAULT_IMP_PER_PV = (1.5, 3.0)   # 实测 0.67–3.04；1.5-3.0 是"设计合理"区间
GEFEI_BASE = 30.0                 # 日UV1000 × ECPM$1 × PV/UV1 × 展示/PV1 = 月$30


def _rng(s, name, default=None):
    """'6' -> (6,6)；'4-8' -> (4,8)；None -> default"""
    if s is None:
        return default
    s = str(s).strip()
    m = re.fullmatch(r"([\d.]+)\s*-\s*([\d.]+)", s)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return (min(a, b), max(a, b))
    try:
        v = float(s)
        return (v, v)
    except ValueError:
        raise SystemExit(f"--{name} 解析失败：{s!r}（用 6 或 4-8）")


def _sw_num(v):
    """'3.4K' -> 3400"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    m = re.fullmatch(r"([\d.]+)\s*([KkMm]?)", s)
    if not m:
        return None
    return float(m.group(1)) * {"": 1, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}[m.group(2)]


def estimate(monthly_uv, ecpm, pv_per_uv, imp_per_pv):
    """月收入区间 = 月UV × PV/UV × 展示/PV × ECPM / 1000"""
    lo = monthly_uv[0] * pv_per_uv[0] * imp_per_pv[0] * ecpm[0] / 1000
    hi = monthly_uv[1] * pv_per_uv[1] * imp_per_pv[1] * ecpm[1] / 1000
    return lo, hi


def main():
    ap = argparse.ArgumentParser(
        description="AdSense 收入量级估算（哥飞口径：UV→PV→展示→收入）",
        formatter_class=argparse.RawDescriptionHelpFormatter)

    src = ap.add_argument_group("流量输入（三选一，或 stdin 管道）")
    src.add_argument("--clicks", type=float, help="词族可捕获点击/月（概览页「点击量」）")
    src.add_argument("--volume", type=float, help="月搜索量（概览页「规模」），需配 --zero-click")
    src.add_argument("--zero-click", type=float, help="零点击率 0-1，仅与 --volume 同用")
    src.add_argument("--daily-uv", type=float, help="日 UV（体检已知站用）")
    src.add_argument("--monthly-uv", type=float, help="月 UV")

    ap.add_argument("--rank", default="2-3", help=f"目标排名 {list(CTR_CURVE)}（默认 2-3）")
    ap.add_argument("--capture", help="直接指定捕获率，如 0.3 或 0.3-0.5（覆盖 --rank）")

    money = ap.add_argument_group("变现参数")
    money.add_argument("--ecpm", help="每千次广告展示收入，如 2.5 或 3-5（推荐）")
    money.add_argument("--imp-per-pv", help=f"广告展示/PV，默认 {DEFAULT_IMP_PER_PV[0]}-{DEFAULT_IMP_PER_PV[1]}")
    money.add_argument("--pv-per-uv", help=f"PV/UV，默认 {DEFAULT_PV_PER_UV[0]}-{DEFAULT_PV_PER_UV[1]}")
    money.add_argument("--rpm", help="Page RPM 快捷式（= ECPM×展示/PV，会掩盖两个杠杆）")

    ap.add_argument("--label", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    # ---- 变现参数：--rpm 与 --ecpm 互斥 ----
    if args.rpm and args.ecpm:
        raise SystemExit("❌ --rpm 已经等于 ECPM×展示/PV，不能与 --ecpm 同用（会重复计算）")
    pv_uv = _rng(args.pv_per_uv, "pv-per-uv", DEFAULT_PV_PER_UV)
    if args.rpm:
        rpm = _rng(args.rpm, "rpm")
        ecpm, imp_pv = rpm, (1.0, 1.0)   # 用 RPM 时把展示/PV 折进去
        money_note = f"Page RPM ${rpm[0]}–${rpm[1]}（未拆分 ECPM/广告位）"
    else:
        if not args.ecpm:
            raise SystemExit("需要 --ecpm（推荐）或 --rpm。ECPM 参考见 revenue-estimation.md 第 3 节")
        ecpm = _rng(args.ecpm, "ecpm")
        imp_pv = _rng(args.imp_per_pv, "imp-per-pv", DEFAULT_IMP_PER_PV)
        money_note = f"ECPM ${ecpm[0]}–${ecpm[1]} × 展示/PV {imp_pv[0]}–{imp_pv[1]}"

    cap_o = _rng(args.capture, "capture") if args.capture else None

    def uv_from_clicks(c):
        if cap_o:
            cap = cap_o
        else:
            if args.rank not in CTR_CURVE:
                raise SystemExit(f"--rank 需为 {list(CTR_CURVE)} 之一")
            cap = CTR_CURVE[args.rank]
        return (c * cap[0], c * cap[1]), cap

    # ---- 流量输入 ----
    cap_used = None
    if args.clicks is not None:
        if args.zero_click is not None:
            raise SystemExit(
                "❌ 双重折算：--clicks 是「点击量」已扣过零点击，不能再传 --zero-click。\n"
                "   要用零点击率请改传 --volume。见 revenue-estimation.md 第 2 节")
        muv, cap_used = uv_from_clicks(args.clicks)
        basis = f"可捕获点击 {args.clicks:,.0f}/月 × 捕获率"
    elif args.volume is not None:
        if args.zero_click is None:
            raise SystemExit("--volume 需要配 --zero-click（如 0.67）")
        if not 0 <= args.zero_click < 1:
            raise SystemExit("--zero-click 需在 [0,1)")
        c = args.volume * (1 - args.zero_click)
        muv, cap_used = uv_from_clicks(c)
        basis = f"月量 {args.volume:,.0f} × (1-{args.zero_click:.0%}) = {c:,.0f} 点击 × 捕获率"
    elif args.daily_uv is not None:
        muv = (args.daily_uv * 30, args.daily_uv * 30)
        basis = f"日UV {args.daily_uv:,.0f} × 30"
    elif args.monthly_uv is not None:
        muv = (args.monthly_uv, args.monthly_uv)
        basis = f"月UV {args.monthly_uv:,.0f}"
    else:
        # stdin：吃 sw_overview.py 的 JSON
        if sys.stdin.isatty():
            raise SystemExit("需要 --clicks/--volume/--daily-uv/--monthly-uv，或管道传入 sw_overview.py 的 JSON")
        data = json.load(sys.stdin)
        rows = data if isinstance(data, list) else [data]
        out = []
        for r in rows:
            c = _sw_num(r.get("clicks"))
            kw = r.get("keyword", "?")
            if not c:
                print(f"{kw:<34} 无点击量数据，跳过（no_data={r.get('no_data')}）", file=sys.stderr)
                continue
            u, cap = uv_from_clicks(c)
            lo, hi = estimate(u, ecpm, pv_uv, imp_pv)
            out.append({"keyword": kw, "clicks": c, "capture": cap,
                        "monthly_usd_low": round(lo, 2), "monthly_usd_high": round(hi, 2)})
        if args.json:
            json.dump(out, sys.stdout, ensure_ascii=False, indent=1); print()
        else:
            print(f"{'关键词':<32}{'可捕获点击':>10}{'捕获率':>12}{'月收入区间':>18}")
            for x in out:
                cap = f"{x['capture'][0]:.0%}-{x['capture'][1]:.0%}"
                rng = f"${x['monthly_usd_low']:.0f}-{x['monthly_usd_high']:.0f}"
                print(f"{x['keyword'][:30]:<32}{x['clicks']:>10,.0f}{cap:>12}{rng:>18}")
            if len(out) > 1:
                t_lo = sum(x["monthly_usd_low"] for x in out)
                t_hi = sum(x["monthly_usd_high"] for x in out)
                print(f"{'合计（若全部拿下）':<32}{'':>10}{'':>12}{f'${t_lo:.0f}-{t_hi:.0f}':>18}")
            print(f"\n变现口径：{money_note}", file=sys.stderr)
            print("⚠️ 词间意图重叠时合计会高估；ECPM 需按目标国家取。", file=sys.stderr)
        return

    lo, hi = estimate(muv, ecpm, pv_uv, imp_pv)
    imp_lo = muv[0] * pv_uv[0] * imp_pv[0]
    imp_hi = muv[1] * pv_uv[1] * imp_pv[1]

    if args.json:
        json.dump({"label": args.label, "basis": basis,
                   "monthly_uv": muv, "capture": cap_used, "pv_per_uv": pv_uv,
                   "imp_per_pv": imp_pv, "ecpm": ecpm,
                   "monthly_impressions": [round(imp_lo), round(imp_hi)],
                   "monthly_usd_low": round(lo, 2), "monthly_usd_high": round(hi, 2)},
                  sys.stdout, ensure_ascii=False, indent=1)
        print()
        return

    print(f"收入估算{'  ' + args.label if args.label else ''}")
    print(f"  月 UV      : {muv[0]:,.0f} – {muv[1]:,.0f}   ({basis})")
    if cap_used:
        src_note = "手工指定" if cap_o else f"排名 {args.rank}，实测 CTR 曲线"
        print(f"  捕获率     : {cap_used[0]:.0%} – {cap_used[1]:.0%}   ({src_note})")
    print(f"  PV/UV      : {pv_uv[0]} – {pv_uv[1]}")
    if not args.rpm:
        print(f"  展示/PV    : {imp_pv[0]} – {imp_pv[1]}   ← 页面广告位设计，今天就能改")
        print(f"  ECPM       : ${ecpm[0]} – ${ecpm[1]}   ← 流量地理+广告主竞价决定")
        print(f"  月广告展示 : {imp_lo:,.0f} – {imp_hi:,.0f}")
    else:
        print(f"  Page RPM   : ${ecpm[0]} – ${ecpm[1]}   （未拆分，建议改用 --ecpm）")
    print(f"  ── 月收入  : ${lo:,.0f} – ${hi:,.0f}")

    # 哥飞基数换算，便于心算校验
    mult = (lo / GEFEI_BASE) if lo else 0
    print(f"\n哥飞基数校验：月$30 基数的 {mult:.1f}× – {hi/GEFEI_BASE:.1f}×", file=sys.stderr)
    print("参数自查：ECPM 用目标国家的了吗？展示/PV 是现状还是优化后？"
          "（calibrate_adsense.py 出自有基准）", file=sys.stderr)
    print("对照检查：与「改现有站广告位 / 提排名」的收益比过了吗？"
          "（revenue-estimation.md 第 6 节）", file=sys.stderr)


if __name__ == "__main__":
    main()
