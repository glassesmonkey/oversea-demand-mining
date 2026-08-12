#!/usr/bin/env python3
"""哥飞版 KD（关键词难度）批量查询：Web.Cafe KD MCP，读 config token。

坑规避：
- token 从 ~/.config/oversea-demand-mining/config.toml 读，绝不硬编码/打印。
- KD 与月量分开采信：本工具只出难度分与前十盘面；哥飞对长尾常取不到量，
  «无量 ≠ 零量»，词量另用 sw_keywords.py 验证。
- MCP 返回 SSE 风格混合体，用正则抠出最外层 JSON。
- 冷查询实测 60-120s（长尾冷词偶尔更久），timeout 默认 240s。
- **服务端有结论缓存**：重跑已查过的词几乎瞬时（报告里标「缓存结果」）——
  失败/超时直接重跑，不心疼；要强制重算传 force（本脚本未暴露，一般不需要）。
- 批量并发别超 2-3 路（fan-out 给多个 agent 时要限流），串行最稳。

用法：
  python3 kd.py "csv merger" "combine csv files"      # 直接给词
  python3 kd.py --file words.txt --gl us --out ./kd    # 从文件读，落盘 markdown
  python3 kd.py "tech pack template" --raw             # 打印完整 markdown 报告
"""
import argparse
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as _config

MCP_URL = "https://seo.web.cafe/kd/mcp?token={token}"


def query(keyword, gl="us", hl="en", timeout=240):
    token = _config.require("web_cafe_kd_token", "哥飞 KD MCP token")
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "estimate_keyword_difficulty",
                   "arguments": {"keyword": keyword, "gl": gl, "hl": hl}},
    }).encode()
    req = urllib.request.Request(
        MCP_URL.format(token=token), data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream",
                 # 坑：urllib 默认 UA(Python-urllib/x.y) 被 403，必须伪装成常规客户端
                 "User-Agent": "curl/8.4.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return {"keyword": keyword, "error": "no-json", "raw": raw[:300]}
    d = json.loads(m.group(0))
    txt = "".join(c.get("text", "") for c in d.get("result", {}).get("content", []))
    return {"keyword": keyword, "markdown": txt, "difficulty": _extract_difficulty(txt)}


def _extract_difficulty(md):
    m = re.search(r"难度分[^0-9]{0,8}([0-9]+(?:\.[0-9]+)?)", md)
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser(description="哥飞版 KD 批量查询")
    ap.add_argument("keywords", nargs="*", help="关键词")
    ap.add_argument("--file", help="关键词文件，每行一个")
    ap.add_argument("--gl", default="us", help="Google 国家码，默认 us")
    ap.add_argument("--hl", default="en")
    ap.add_argument("--out", help="落盘目录（每词一个 .md）")
    ap.add_argument("--raw", action="store_true", help="打印完整 markdown 报告")
    args = ap.parse_args()

    words = list(args.keywords)
    if args.file:
        words += [ln.strip() for ln in open(args.file) if ln.strip() and not ln.startswith("#")]
    if not words:
        ap.error("给出关键词或 --file")

    try:
        _config.require("web_cafe_kd_token", "哥飞 KD MCP token")
    except _config.MissingConfig as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

    if args.out:
        os.makedirs(args.out, exist_ok=True)
    for i, kw in enumerate(words, 1):
        res = query(kw, gl=args.gl, hl=args.hl)
        diff = res.get("difficulty")
        print(f"[{i}] {kw} => KD {diff if diff is not None else '?'}")
        if args.raw and res.get("markdown"):
            print(res["markdown"])
        if args.out and res.get("markdown"):
            safe = re.sub(r"[^\w]+", "_", kw).strip("_")
            open(os.path.join(args.out, f"{safe}.md"), "w").write(res["markdown"])


if __name__ == "__main__":
    main()
