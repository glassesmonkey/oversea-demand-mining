#!/usr/bin/env python3
"""前置自检：Python 版本、依赖、CDP 连通、配置状态。跑一次就知道缺什么。

用法：python3 scripts/check_deps.py [--base-url https://sim.3ue.co]
"""
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def line(ok, label, detail=""):
    mark = "✓" if ok else "✗"
    print(f"  {mark} {label}" + (f" — {detail}" if detail else ""))
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=None)
    args = parser.parse_args(argv)
    all_ok = True
    print("oversea-demand-mining 自检\n")

    # 1. Python
    print("运行时:")
    py_ok = sys.version_info >= (3, 11)
    all_ok &= line(py_ok, f"Python {sys.version_info.major}.{sys.version_info.minor}",
                   "" if py_ok else "需要 3.11+（config.toml 用 tomllib 解析）")

    # 2. 依赖
    print("\n依赖:")
    try:
        import websocket  # noqa
        line(True, "websocket-client", getattr(websocket, "__version__", ""))
    except Exception:
        all_ok &= line(False, "websocket-client", "pip3 install websocket-client")

    # 3. 系统工具（macOS 无 timeout）
    print("\n系统工具（可选）:")
    line(bool(shutil.which("timeout")), "timeout",
         "macOS 缺此命令属正常；长任务改用后台任务+pgrep 轮询，见 references/env-pitfalls.md")
    line(bool(shutil.which("curl")), "curl")

    # 4. 配置
    print("\n配置:")
    try:
        import config
        s = config.status()
        line(s["exists"], "config.toml 存在", s["path"])
        line(s["web_cafe_kd_token"], "web_cafe_kd_token 已填", "kd.py 需要")
        line(s["capsolver_api_key"], "capsolver_api_key 已填",
             "仅解 Turnstile/reCAPTCHA 时需要，可留空")
        if not s["exists"]:
            all_ok = False
        import similarweb_source
        base_url = similarweb_source.resolve_base_url(args.base_url)
        line(True, "Similarweb 数据源", similarweb_source.source_host(base_url))
    except Exception as e:
        all_ok &= line(False, "config 读取", str(e))

    # 5. CDP
    print("\n浏览器 CDP（可选，Similarweb/Guru/PPH 采集需要）:")
    try:
        import cdp
        ok, msg = cdp.probe()
        line(ok, f"CDP {cdp._default_port()}", msg if ok else msg + "（启动带 --remote-debugging-port 的 Chrome）")
    except Exception as e:
        line(False, "CDP 探测", str(e))

    print("\n" + ("全部就绪。" if all_ok else "有缺失项（见上 ✗），补齐后再跑采集脚本。"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
