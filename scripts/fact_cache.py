#!/usr/bin/env python3
"""验证码挑战指纹缓存：防止对同一个挑战重复建 CapSolver 任务（重复付费）。

移植自 easybacklink 的 captcha_challenge_fact_cache.js，**关键改动：改为磁盘持久化**。
原版是进程内 Map；本 skill 每次调用脚本都是新进程，内存缓存等于没有，
所以落盘到 ~/.cache/oversea-demand-mining/captcha_facts.json。

TTL 语义（沿用原版）：
- 成功事实 5 分钟：同一挑战短时间内重复出现，直接复用结论，不再付费。
- 失败事实 30 秒：失败可能是暂时的，短退避后允许重试。

指纹口径：页面 URL（剥离 hash 与敏感 query）+ 挑战类型 + sitekey + action/cdata + 图片哈希。
只缓存**安全字段**（状态/类型/原因），**绝不缓存 token 或明文答案**。

用法（作为库）：
    from fact_cache import FactCache
    c = FactCache()
    r = c.inspect(challenge)
    if r["should_create_provider_task"]:
        ...  # 真去付费解
        c.remember(challenge, outcome="success", provider_fact={...})
    else:
        ...  # 复用 r["provider_fact"]，省一次钱

CLI：
    python3 fact_cache.py --stats     # 看缓存条目数
    python3 fact_cache.py --clear     # 清空
"""
import argparse
import hashlib
import json
import os
import re
import time
import urllib.parse

SUCCESS_TTL_MS = 5 * 60 * 1000
FAILURE_TTL_MS = 30 * 1000

CACHE_PATH = os.path.expanduser("~/.cache/oversea-demand-mining/captcha_facts.json")

# query 参数里这些 key 会变（每次刷新都不同），进指纹会导致缓存永不命中
_SENSITIVE_QUERY = re.compile(
    r"(?:^|[_-])(?:access|api|auth|authorization|captcha|challenge|code|credential|csrf|jwt|"
    r"key|magic|nonce|oauth|password|secret|session|signature|state|ticket|token)(?:$|[_-])",
    re.I,
)
# 只有这些字段允许被缓存——绝不含 token/答案
_SAFE_FACT_KEYS = ("status", "provider", "challenge_type", "task_type",
                   "reason_code", "reason", "attempted", "solved", "applied")


def _bounded(v, n):
    return "" if v is None else str(v).strip()[:n]


def _canonical_url(value):
    """剥 hash、剔除敏感 query、排序参数——让同一页面的多次访问指纹一致。"""
    try:
        u = urllib.parse.urlsplit(str(value or ""))
        if u.scheme not in ("http", "https") or "@" in (u.netloc or ""):
            return ""
        pairs = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True)
                 if not _SENSITIVE_QUERY.search(k)]
        pairs.sort()
        return urllib.parse.urlunsplit(
            (u.scheme, u.netloc, u.path, urllib.parse.urlencode(pairs), "")
        )
    except Exception:
        return ""


def _image_hash(challenge):
    supplied = _bounded(challenge.get("image_hash"), 300).lower()
    if re.fullmatch(r"[a-z0-9_-]+:[a-f0-9]{16,128}", supplied):
        return supplied
    if re.fullmatch(r"[a-f0-9]{16,128}", supplied):
        return f"supplied:{supplied}"
    body = challenge.get("body") or challenge.get("image_body")
    if not body:
        return ""
    raw = body if isinstance(body, (bytes, bytearray)) else str(body).encode()
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def fingerprint(challenge):
    norm = {
        "page_url": _canonical_url(challenge.get("websiteURL") or challenge.get("page_url")
                                   or challenge.get("url")),
        "challenge_type": _bounded(challenge.get("type") or challenge.get("challenge_type")
                                   or "unknown", 80).lower(),
        "sitekey": _bounded(challenge.get("websiteKey") or challenge.get("sitekey"), 1000),
        "action": _bounded(challenge.get("action") or challenge.get("pageAction"), 300),
        "cdata": _bounded(challenge.get("cdata"), 2000),
        "image_hash": _image_hash(challenge),
    }
    digest = hashlib.sha256(json.dumps(norm, sort_keys=True).encode()).hexdigest()
    return f"captcha_challenge_{digest}"


def _sanitize(fact):
    """只留白名单里的布尔/短字符串字段；token 一律丢弃。"""
    if not isinstance(fact, dict):
        return {}
    out = {}
    for k in _SAFE_FACT_KEYS:
        v = fact.get(k)
        if isinstance(v, bool):
            out[k] = v
        elif isinstance(v, str) and v.strip():
            out[k] = v.strip()[:160]
    return out


class FactCache:
    def __init__(self, path=CACHE_PATH, success_ttl_ms=SUCCESS_TTL_MS,
                 failure_ttl_ms=FAILURE_TTL_MS):
        self.path = path
        self.success_ttl = int(success_ttl_ms)
        self.failure_ttl = int(failure_ttl_ms)

    def _load(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except Exception:
            return {}

    def _save(self, facts):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(facts, f)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except Exception:
            pass

    def inspect(self, challenge, now_ms=None):
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        fp = fingerprint(challenge)
        facts = self._load()
        got = facts.get(fp)
        if not got or got.get("expires_at_ms", 0) <= now:
            if got:
                facts.pop(fp, None)
                self._save(facts)
            return {"challenge_fingerprint": fp, "provider_fact_reused": False,
                    "retry_after_ms": 0, "should_create_provider_task": True,
                    "provider_fact": None}
        return {"challenge_fingerprint": fp, "provider_fact_reused": True,
                "retry_after_ms": max(0, got["expires_at_ms"] - now),
                "should_create_provider_task": False,
                "provider_fact": got.get("provider_fact") or {}}

    def remember(self, challenge, outcome, provider_fact=None, now_ms=None):
        if outcome not in ("success", "failure"):
            raise ValueError("outcome 必须是 success 或 failure")
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        fp = fingerprint(challenge)
        ttl = self.success_ttl if outcome == "success" else self.failure_ttl
        safe = _sanitize(provider_fact or {})
        facts = self._load()
        # 顺手清理过期项，避免文件无限增长
        facts = {k: v for k, v in facts.items() if v.get("expires_at_ms", 0) > now}
        facts[fp] = {"outcome": outcome, "provider_fact": safe, "expires_at_ms": now + ttl}
        self._save(facts)
        return {"challenge_fingerprint": fp, "provider_fact_reused": False,
                "retry_after_ms": ttl, "should_create_provider_task": False,
                "provider_fact": safe}

    def size(self):
        now = int(time.time() * 1000)
        return sum(1 for v in self._load().values() if v.get("expires_at_ms", 0) > now)

    def clear(self):
        self._save({})


def main():
    ap = argparse.ArgumentParser(description="验证码指纹缓存（防重复付费）")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--clear", action="store_true")
    args = ap.parse_args()
    c = FactCache()
    if args.clear:
        c.clear()
        print("cleared")
    print(f"cache path : {c.path}")
    print(f"live facts : {c.size()}")


if __name__ == "__main__":
    main()
