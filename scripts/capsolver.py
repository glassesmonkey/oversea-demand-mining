#!/usr/bin/env python3
"""CapSolver HTTP 客户端（Python 移植自 easybacklink 的 capsolver.js）。

⚠️ 适用边界（务必先读 references/captcha-strategy.md）：
  能解：Cloudflare **Turnstile 小组件**、reCAPTCHA v2 / v2-enterprise / v3、图片验证码
  不能解：Cloudflare **5s 盾 / Managed Challenge**（Upwork 那种整页拦截）、
          hCaptcha、AWS WAF —— 这些没有 ProxyLess 任务类型，花钱也解不了。
          遇到它们应换信源，不要硬刚。

坑规避：
- API key 从 config.toml 读，绝不硬编码、绝不打印。
- errorId != 0 即失败（HTTP 200 也可能是业务失败）。
- solveTask 轮询：默认 120s 超时 / 3s 间隔。
- 解出的 token/明文**不放进普通返回字段**，用 _SENSITIVE 私有键携带，
  避免 json.dumps / 日志 / 上报把它带出去（对应 JS 版的 Symbol 技巧）。

用法：
  python3 capsolver.py --selftest              # 只验配置与端点可达，不建任务、不花钱
  python3 capsolver.py --balance               # 查余额
"""
import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as _config

API_BASE_DEFAULT = "https://api.capsolver.com"

# 私有键：携带敏感解，不参与 json 序列化
_SENSITIVE = "__capsolver_sensitive_solution__"

ENABLED_CHALLENGE_TYPES = {
    "recaptcha_v2", "recaptcha_v2_enterprise", "recaptcha_v3", "turnstile", "image_to_text",
}
# 明确解不了的：检出即降级换信源
UNSUPPORTED_CHALLENGE_TYPES = {
    "hcaptcha", "aws_waf", "recaptcha_v3_enterprise", "cloudflare_challenge",
}


class CapSolverError(Exception):
    pass


class Receipt(dict):
    """dict 子类：敏感解挂在实例属性上，不进 dict（json.dumps 带不出去）。"""

    def solution(self):
        return getattr(self, _SENSITIVE, None)

    def _set_solution(self, value):
        object.__setattr__(self, _SENSITIVE, value)


class CapSolverClient:
    def __init__(self, api_key=None, api_base=None, proxy_server=None):
        self.api_key = api_key or _config.get("capsolver_api_key")
        if not self.api_key:
            raise CapSolverError(
                "capsolver_api_key 未配置。编辑 "
                f"{_config.config_path()} 填入 capsolver_api_key。"
            )
        self.api_base = (api_base or _config.get("capsolver_api_base")
                         or API_BASE_DEFAULT).rstrip("/")
        self.proxy = proxy_server or _config.get("proxy_server")

    def _post(self, path, body, timeout=60):
        data = json.dumps(body).encode()
        req = urllib.request.Request(
            f"{self.api_base}{path}", data=data,
            headers={"Content-Type": "application/json", "User-Agent": "curl/8.4.0"},
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
        ) if self.proxy else urllib.request.build_opener()
        with opener.open(req, timeout=timeout) as r:
            raw = r.read().decode()
        try:
            j = json.loads(raw)
        except json.JSONDecodeError:
            raise CapSolverError(f"CapSolver 返回非 JSON：{raw[:300]}")
        if j.get("errorId") and int(j["errorId"]) != 0:
            raise CapSolverError(
                f"CapSolver 错误 {j.get('errorCode')}: {j.get('errorDescription')}"
            )
        return j

    def balance(self):
        return self._post("/getBalance", {"clientKey": self.api_key})

    def create_task(self, task, app_id=None, callback_url=None):
        body = {"clientKey": self.api_key, "task": task}
        if app_id:
            body["appId"] = app_id
        if callback_url:
            body["callbackUrl"] = callback_url
        return self._post("/createTask", body)

    def get_task_result(self, task_id):
        return self._post("/getTaskResult", {"clientKey": self.api_key, "taskId": task_id})

    def solve_task(self, task, timeout_sec=120, poll_interval=3.0):
        created = self.create_task(task)
        if created.get("status") == "ready" and created.get("solution"):
            return created
        task_id = created.get("taskId")
        if not task_id:
            raise CapSolverError("createTask 未返回 taskId 也未直接给解。")
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            time.sleep(poll_interval)
            res = self.get_task_result(task_id)
            if res.get("status") == "ready":
                return res
            st = res.get("status")
            if st and st not in ("idle", "processing"):
                raise CapSolverError(f"CapSolver 任务状态异常：{st}")
        raise CapSolverError(f"CapSolver 任务超时（{timeout_sec}s）。")


def to_capsolver_task(challenge):
    """challenge dict → CapSolver task body。对应 JS toCapSolverTask。"""
    t = challenge["type"]
    if t == "image_to_text":
        return {"type": "ImageToTextTask", "module": "common", "body": challenge.get("body")}
    if t == "turnstile":
        task = {"type": "AntiTurnstileTaskProxyLess",
                "websiteURL": challenge["websiteURL"], "websiteKey": challenge["websiteKey"]}
        meta = {}
        if challenge.get("action"):
            meta["action"] = challenge["action"]
        if challenge.get("cdata"):
            meta["cdata"] = challenge["cdata"]
        if meta:
            task["metadata"] = meta
        return task
    if t == "recaptcha_v3":
        return {"type": "ReCaptchaV3TaskProxyLess",
                "websiteURL": challenge["websiteURL"], "websiteKey": challenge["websiteKey"],
                "pageAction": challenge.get("pageAction") or "submit"}
    if t == "recaptcha_v2_enterprise":
        task = {"type": "ReCaptchaV2EnterpriseTaskProxyLess",
                "websiteURL": challenge["websiteURL"], "websiteKey": challenge["websiteKey"],
                "isInvisible": bool(challenge.get("isInvisible"))}
        if challenge.get("enterprisePayload"):
            task["enterprisePayload"] = challenge["enterprisePayload"]
        return task
    return {"type": "ReCaptchaV2TaskProxyLess",
            "websiteURL": challenge["websiteURL"], "websiteKey": challenge["websiteKey"],
            "isInvisible": bool(challenge.get("isInvisible"))}


def solve_challenge(challenge, client=None, timeout_sec=120):
    """解一个 challenge，返回 Receipt（敏感解走 .solution()，不进 dict）。"""
    t = str(challenge.get("type", "")).lower()
    if t in UNSUPPORTED_CHALLENGE_TYPES:
        return Receipt(attempted=False, solved=False, challenge_type=t,
                       reason="captcha_type_not_enabled",
                       hint="CapSolver 无此类型的 ProxyLess 任务；换信源，勿硬刚。")
    if t not in ENABLED_CHALLENGE_TYPES:
        return Receipt(attempted=False, solved=False, challenge_type=t or "unknown",
                       reason="no_supported_captcha")
    if t != "image_to_text" and not challenge.get("websiteKey"):
        return Receipt(attempted=False, solved=False, challenge_type=t,
                       reason="captcha_sitekey_missing")
    if t == "image_to_text" and not challenge.get("body"):
        return Receipt(attempted=False, solved=False, challenge_type=t,
                       reason="captcha_image_missing")

    try:
        client = client or CapSolverClient()
    except CapSolverError as e:
        return Receipt(attempted=False, solved=False, challenge_type=t,
                       reason="capsolver_not_configured", detail=str(e))

    task = to_capsolver_task(challenge)
    try:
        res = client.solve_task(task, timeout_sec=timeout_sec)
    except CapSolverError as e:
        msg = str(e).lower()
        reason = ("captcha_provider_timeout" if "超时" in str(e) or "timed out" in msg
                  else "captcha_provider_failed")
        return Receipt(attempted=True, solved=False, provider="capsolver",
                       challenge_type=t, task_type=task["type"], reason=reason, detail=str(e))

    sol = res.get("solution") or {}
    raw = (sol.get("text") or (sol.get("answers") or [None])[0]) if t == "image_to_text" \
        else (sol.get("gRecaptchaResponse") or sol.get("token"))
    if not isinstance(raw, str) or not raw:
        return Receipt(attempted=True, solved=False, provider="capsolver",
                       challenge_type=t, task_type=task["type"],
                       reason="missing_solution_text" if t == "image_to_text"
                       else "missing_solution_token")

    r = Receipt(attempted=True, solved=True, provider="capsolver", challenge_type=t,
                task_type=task["type"],
                solution_kind="text" if t == "image_to_text" else "token")
    r._set_solution(raw)
    return r


def main():
    ap = argparse.ArgumentParser(description="CapSolver 客户端（自检/余额）")
    ap.add_argument("--selftest", action="store_true", help="验配置与端点可达，不建任务不花钱")
    ap.add_argument("--balance", action="store_true", help="查询余额")
    args = ap.parse_args()

    if args.selftest:
        key_ok = bool(_config.get("capsolver_api_key"))
        print(f"config path : {_config.config_path()}")
        print(f"api key set : {key_ok}")
        base = _config.get("capsolver_api_base") or API_BASE_DEFAULT
        print(f"api base    : {base}")
        if not key_ok:
            print("\ncapsolver_api_key 未填——仅在需要解 Turnstile/reCAPTCHA 时才需要，可留空。")
            return 0
        try:
            b = CapSolverClient().balance()
            print(f"endpoint    : 可达（balance={b.get('balance')}）")
        except Exception as e:
            print(f"endpoint    : 不可达 — {e}")
            return 1
        return 0

    if args.balance:
        print(json.dumps(CapSolverClient().balance(), ensure_ascii=False))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
