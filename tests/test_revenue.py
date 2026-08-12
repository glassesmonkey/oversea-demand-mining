#!/usr/bin/env python3
"""收入估算的回归测试。公式/系数改动后跑一次，防止静默改坏。

    python3 tests/test_revenue.py

黄金用例来自哥飞公开算例（第三方基准，不是自证），以及本机 AdSense 实测恒等式。
不联网、不读私有配置，可随 skill 分发。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
RM = os.path.join(SCRIPTS, "revenue_model.py")
CA = os.path.join(SCRIPTS, "calibrate_adsense.py")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✓' if cond else '✗'} {name}" + (f" — {detail}" if detail and not cond else ""))


def run(args, stdin=None):
    r = subprocess.run([sys.executable, RM] + args, capture_output=True, text=True, input=stdin)
    return r


def run_json(args, stdin=None):
    r = run(args + ["--json"], stdin)
    if r.returncode != 0:
        return None, r
    try:
        return json.loads(r.stdout), r
    except json.JSONDecodeError:
        return None, r


def main():
    print("收入估算回归测试\n")

    # ---- 1. 哥飞基数：日UV1000 × ECPM$1 × PV/UV1 × 展示/PV1 = 月 $30 ----
    print("哥飞黄金用例:")
    d, r = run_json(["--daily-uv", "1000", "--ecpm", "1", "--pv-per-uv", "1", "--imp-per-pv", "1"])
    check("基数 = 月$30", d and abs(d["monthly_usd_low"] - 30) < 0.01,
          f"got {d['monthly_usd_low'] if d else r.stderr[:120]}")

    # ---- 2. 哥飞 calculator-online.net 算例 = $21,240 ----
    d, r = run_json(["--daily-uv", "60000", "--ecpm", "2.5",
                     "--pv-per-uv", "2.36", "--imp-per-pv", "2"])
    check("calculator-online.net = $21,240",
          d and abs(d["monthly_usd_low"] - 21240) < 1,
          f"got {d['monthly_usd_low'] if d else r.stderr[:120]}")

    # ---- 3. 防呆：双重折算必须报错 ----
    print("\n防呆:")
    r = run(["--clicks", "1200", "--zero-click", "0.67", "--ecpm", "3"])
    check("--clicks + --zero-click 被拒", r.returncode != 0 and "双重折算" in (r.stdout + r.stderr))

    r = run(["--daily-uv", "1000", "--ecpm", "3", "--rpm", "5"])
    check("--ecpm + --rpm 互斥被拒", r.returncode != 0 and "不能与" in (r.stdout + r.stderr))

    r = run(["--daily-uv", "1000"])
    check("缺 --ecpm/--rpm 被拒", r.returncode != 0)

    r = run(["--volume", "3400", "--ecpm", "3"])
    check("--volume 缺 --zero-click 被拒", r.returncode != 0)

    r = run(["--clicks", "1000", "--rank", "99", "--ecpm", "3"])
    check("非法 --rank 被拒", r.returncode != 0)

    # ---- 4. 口径一致性 ----
    print("\n口径一致性:")
    # volume × (1-zero) 应等价于直接给 clicks
    a, _ = run_json(["--volume", "3400", "--zero-click", "0.5", "--rank", "2-3",
                     "--ecpm", "3", "--pv-per-uv", "2", "--imp-per-pv", "2"])
    b, _ = run_json(["--clicks", "1700", "--rank", "2-3",
                     "--ecpm", "3", "--pv-per-uv", "2", "--imp-per-pv", "2"])
    check("volume×(1-零点击) ≡ clicks",
          a and b and abs(a["monthly_usd_low"] - b["monthly_usd_low"]) < 0.01)

    # Page RPM 快捷式 ≡ ECPM × 展示/PV
    a, _ = run_json(["--monthly-uv", "10000", "--ecpm", "2", "--imp-per-pv", "3", "--pv-per-uv", "1"])
    b, _ = run_json(["--monthly-uv", "10000", "--rpm", "6", "--pv-per-uv", "1"])
    check("--rpm 6 ≡ --ecpm 2 × --imp-per-pv 3",
          a and b and abs(a["monthly_usd_low"] - b["monthly_usd_low"]) < 0.01)

    # 线性性：UV 翻倍 → 收入翻倍
    a, _ = run_json(["--monthly-uv", "1000", "--ecpm", "3", "--pv-per-uv", "2", "--imp-per-pv", "2"])
    b, _ = run_json(["--monthly-uv", "2000", "--ecpm", "3", "--pv-per-uv", "2", "--imp-per-pv", "2"])
    check("UV 翻倍 → 收入翻倍",
          a and b and abs(b["monthly_usd_low"] - 2 * a["monthly_usd_low"]) < 0.01)

    # 排名越靠后收入越低
    hi, _ = run_json(["--clicks", "1000", "--rank", "2-3", "--ecpm", "3"])
    lo, _ = run_json(["--clicks", "1000", "--rank", "8-10", "--ecpm", "3"])
    check("排名 2-3 收入 > 8-10", hi and lo and hi["monthly_usd_low"] > lo["monthly_usd_low"] * 5)

    # ---- 5. calibrate: Page RPM = ECPM × 展示/PV 恒等式 ----
    print("\ncalibrate_adsense 恒等式:")
    fixture = os.path.join(HERE, "fixtures", "adsense_sample.csv")
    r = subprocess.run([sys.executable, CA, fixture, "--json"], capture_output=True, text=True)
    ok = r.returncode == 0
    if ok:
        data = json.loads(r.stdout)
        bad = [s["site"] for s in data["sites"]
               if s["pv"] >= 300 and abs(s["ecpm"] * s["imp_per_pv"] - s["rpm"]) > 0.03]
        check("每站 ECPM×展示/PV = PageRPM", not bad, f"偏差站: {bad}")
        check("英文表头 CSV 可解析", data["summary"]["sites_earning"] >= 2)
        # 范围纪律：默认只出系数，不做站点优化建议
        check("默认不输出存量收益（范围纪律）", not data.get("ad_density_upside"))
    ru = subprocess.run([sys.executable, CA, fixture, "--upside", "--json"],
                        capture_output=True, text=True)
    if ru.returncode == 0:
        du = json.loads(ru.stdout)
        check("--upside 才输出，且识别出低密度站",
              any(x["site"] == "example-wasted-traffic.org" for x in du["ad_density_upside"]))
    else:
        check("calibrate 可运行", False, r.stderr[:150])

    # 中文界面导出（用户实际场景）——列名映射必须同样工作
    fzh = os.path.join(HERE, "fixtures", "adsense_sample_zh.csv")
    rz = subprocess.run([sys.executable, CA, fzh, "--json"], capture_output=True, text=True)
    if rz.returncode == 0:
        dz = json.loads(rz.stdout)
        check("中文表头 CSV 可解析", dz["summary"]["sites_earning"] == 3,
              f"got {dz['summary']['sites_earning']}")
        check("中文表头下 ECPM 正确提取",
              all(s["ecpm"] > 0 for s in dz["sites"]))
    else:
        check("中文表头 CSV 可解析", False, rz.stderr[:150])

    # ---- 汇总 ----
    print(f"\n{'—' * 46}")
    print(f"通过 {len(PASS)} / {len(PASS) + len(FAIL)}")
    if FAIL:
        print("失败：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
