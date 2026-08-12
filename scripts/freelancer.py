#!/usr/bin/env python3
"""Freelancer 公开 API 采集：按技能标签拉活跃项目。无需浏览器、无需登录——最稳的信源。

坑规避（本轮实战）：
- 必须用 jobs[]=<skill_id> 过滤；`query` 参数是松散匹配，相关性极差，不可用。
- 技能列表接口的 result.jobs 是「按分类 id 的 dict」不是 list，解析要遍历 values。
- 单标签偶发 SSL EOF 断连：跳过该标签继续，不中断整轮。

用法：
  # 列出技能标签（找 id）
  python3 freelancer.py --list-skills | grep -i excel
  # 按技能 id 拉活跃单
  python3 freelancer.py --skill 55 --skill 39 --limit 200 --out ./fl_raw
  # 或从文件读 id（每行 "id  name"）
  python3 freelancer.py --skills-file skills.txt --out ./fl_raw
"""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import ssl
import sys
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
API = "https://www.freelancer.com/api/projects/0.1"
BUYER_HASH_NAMESPACE = b"oversea-demand-mining:freelancer-buyer:v1"
BUYER_SALT_PATH = os.environ.get(
    "OVERSEA_DEMAND_BUYER_SALT_PATH",
    os.path.expanduser("~/.cache/oversea-demand-mining/buyer_hash_salt"),
)
RAW_IDENTITY_FIELDS = {"owner_id", "owner_id_new", "owner_info"}


def _get(url, timeout=40, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except (ssl.SSLError, urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(2 + attempt)
    raise last


def list_skills():
    """返回 [{'id','name','cat'}]。坑：result.jobs 是按分类 id 的 dict。"""
    d = _get(f"{API}/categories/?job_details=true&lang=en")
    jobs = d["result"]["jobs"]
    out = []
    for _cat_id, arr in jobs.items():
        for j in arr:
            out.append({"id": j["id"], "name": j["name"], "cat": j["category"]["name"]})
    return out


def fetch_active(job_id, offset, limit=100):
    q = urllib.parse.urlencode({
        "jobs[]": job_id, "limit": limit, "offset": offset,
        "full_description": "true", "job_details": "true",
        "user_details": "true", "compact": "false",
    })
    return _get(f"{API}/projects/active/?{q}")


def project_from_detail_response(response):
    """Return the official detail endpoint's direct ``result`` project shape."""
    return response.get("result", {}) if isinstance(response, dict) else {}


def fetch_project_detail(project_id):
    """Fetch one project solely for buyer grouping; callers must not persist raw detail."""
    q = urllib.parse.urlencode({
        "full_description": "true", "job_details": "true",
        "user_details": "true",
    })
    return project_from_detail_response(_get(f"{API}/projects/{int(project_id)}/?{q}"))


def load_buyer_salt(path=BUYER_SALT_PATH):
    """Load or create a private local salt so pseudonyms remain stable across runs."""
    if os.path.exists(path):
        with open(path, "rb") as f:
            salt = f.read()
        if salt:
            return salt
        raise RuntimeError(f"buyer salt file is empty: {path}")
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    salt = secrets.token_bytes(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Another process won the create race; use its salt rather than diverging.
        with open(path, "rb") as f:
            concurrent_salt = f.read()
        if concurrent_salt:
            return concurrent_salt
        raise RuntimeError(f"buyer salt file is empty: {path}")
    try:
        os.write(fd, salt)
    finally:
        os.close(fd)
    return salt


def buyer_group_from_detail(project, *, salt):
    """Return a stable pseudonymous buyer group or an explicit unavailable status.

    Raw identity values are used only in memory as HMAC input and are never returned.
    """
    project = project if isinstance(project, dict) else {}
    source = None
    raw = None
    for candidate in ("owner_id_new", "owner_id"):
        value = project.get(candidate)
        if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
            continue
        source, raw = candidate, value
        break
    if raw is None:
        return {"status": "buyer_identity_unavailable", "key": None, "source": None}
    msg = BUYER_HASH_NAMESPACE + b":" + str(raw).encode()
    key = hmac.new(bytes(salt), msg, hashlib.sha256).hexdigest()[:16]
    return {"status": "available", "key": f"flb_{key}", "source": source}


def sanitize_project(project):
    """Copy a project without raw buyer identity fields."""
    return {k: v for k, v in project.items() if k not in RAW_IDENTITY_FIELDS}


def enrich_project_buyer(project, *, salt, cache):
    clean = sanitize_project(project)
    pid = project.get("id")
    if pid in cache:
        clean["buyer_group"] = cache[pid]
        return clean
    try:
        group = buyer_group_from_detail(fetch_project_detail(pid), salt=salt)
    except Exception as exc:
        group = {"status": "buyer_identity_fetch_error", "key": None,
                 "source": None, "error_type": type(exc).__name__}
    cache[pid] = group
    clean["buyer_group"] = group
    return clean


def collect(skill_ids, limit=200, out_dir=None, pause=1.0, enrich_buyers=False):
    """拉每个技能标签的活跃单，返回 {skill_id: [projects]}；out_dir 非空则落盘。"""
    result = {}
    total = 0
    buyer_cache = {}
    buyer_salt = load_buyer_salt() if enrich_buyers else None
    for jid in skill_ids:
        rows = []
        for off in range(0, max(limit, 1), 100):
            try:
                d = fetch_active(jid, off, min(100, limit - off))
            except Exception as e:
                print(f"  ERR skill={jid} offset={off}: {e}", file=sys.stderr)
                continue  # SSL EOF 等：跳过不中断
            projs = d.get("result", {}).get("projects", [])
            if enrich_buyers:
                projs = [enrich_project_buyer(p, salt=buyer_salt, cache=buyer_cache) for p in projs]
            else:
                projs = [sanitize_project(p) for p in projs]
            rows.extend(projs)
            if len(projs) < 100:
                break
            time.sleep(pause)
        result[jid] = rows
        total += len(rows)
        print(f"skill {jid:>6}: {len(rows):>4}  (cum={total})", file=sys.stderr)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            json.dump(rows, open(os.path.join(out_dir, f"{jid}.json"), "w"), ensure_ascii=False)
        time.sleep(pause)
    return result


def _read_skills_file(path):
    ids = []
    for ln in open(path):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        ids.append(int(ln.split()[0]))
    return ids


def main():
    ap = argparse.ArgumentParser(description="Freelancer 活跃项目采集（按技能标签）")
    ap.add_argument("--list-skills", action="store_true", help="打印全部技能标签 id/name/分类")
    ap.add_argument("--skill", type=int, action="append", default=[], help="技能 id，可多次")
    ap.add_argument("--skills-file", help="技能 id 文件，每行 'id  name'")
    ap.add_argument("--limit", type=int, default=200, help="每标签最多拉多少条（100 的倍数）")
    ap.add_argument("--out", help="落盘目录（每技能一个 json）")
    ap.add_argument("--enrich-buyers", action="store_true",
                    help="逐项目读详情并添加稳定伪匿名 buyer_group；原始 owner 字段永不输出")
    args = ap.parse_args()

    if args.list_skills:
        for s in sorted(list_skills(), key=lambda x: (x["cat"], x["name"])):
            print(f"{s['id']:>6}\t{s['name']}\t{s['cat']}")
        return

    ids = list(args.skill)
    if args.skills_file:
        ids += _read_skills_file(args.skills_file)
    if not ids:
        ap.error("需要 --skill / --skills-file，或用 --list-skills 先找 id")

    res = collect(ids, limit=args.limit, out_dir=args.out,
                  enrich_buyers=args.enrich_buyers)
    if not args.out:
        json.dump({str(k): v for k, v in res.items()}, sys.stdout, ensure_ascii=False)
    print(f"\nTOTAL {sum(len(v) for v in res.values())}", file=sys.stderr)


if __name__ == "__main__":
    main()
