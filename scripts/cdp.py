#!/usr/bin/env python3
"""CDP 后台标签页助手：连用户已登录的真实 Chrome（默认 9222），创建 background target。

坑规避（本轮实战）：
- background:true 创建标签页，不抢用户焦点。
- 只操作自建 tab，任务结束 close()；不碰用户已有 tab。
- 复用真实 Chrome 的登录态（Similarweb 等）——这是过 Cloudflare Managed Challenge 的主要手段。

依赖：websocket-client（check_deps.py 会检测）。
用法（作为库）：
    from cdp import Tab
    t = Tab()               # 端口取 config.cdp_port 或 9222
    t.enable(); t.goto(url, wait=8)
    val = t.js("document.title")
    t.close()
"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import config as _config
except Exception:
    _config = None

from websocket import create_connection  # websocket-client


def _ws_connect(url, timeout):
    """Chrome 150+ 会校验 WebSocket Origin；本地只读 CDP 连接不发送 Origin。"""
    return create_connection(url, timeout=timeout, suppress_origin=True)


def _default_port():
    if _config:
        try:
            return int(_config.get("cdp_port", 9222) or 9222)
        except Exception:
            pass
    return 9222


class Tab:
    def __init__(self, url="about:blank", port=None, connect_timeout=30, wait_after_create=0.0):
        self.port = port or _default_port()
        self.tid = self._new_target(url)
        if wait_after_create:
            time.sleep(wait_after_create)
        self.ws = _ws_connect(
            f"ws://127.0.0.1:{self.port}/devtools/page/{self.tid}", timeout=120
        )
        self.msg_id = 0

    # ---- 连接管理 ----
    def _browser_ws(self):
        v = json.load(
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=10)
        )
        return v["webSocketDebuggerUrl"]

    def _new_target(self, url):
        ws = _ws_connect(self._browser_ws(), timeout=30)
        ws.send(json.dumps({"id": 1, "method": "Target.createTarget",
                            "params": {"url": url, "background": True}}))
        try:
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    return m["result"]["targetId"]
        finally:
            ws.close()

    # ---- 基本 CDP 调用 ----
    def send(self, method, params=None, timeout=60):
        self.msg_id += 1
        mid = self.msg_id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            self.ws.settimeout(max(1, end - time.time()))
            try:
                m = json.loads(self.ws.recv())
            except Exception:
                continue
            if m.get("id") == mid:
                return m
        raise TimeoutError(method)

    def enable(self):
        self.send("Page.enable")
        self.send("Runtime.enable")

    def goto(self, url, wait=5):
        self.send("Page.navigate", {"url": url})
        time.sleep(wait)

    def js(self, expr, timeout=60):
        r = self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True,
        }, timeout=timeout)
        res = r.get("result", {})
        if res.get("exceptionDetails"):
            return {"__error__": str(res["exceptionDetails"])[:400]}
        return res.get("result", {}).get("value")

    def wait_text(self, markers, timeout=45, interval=2.0, settle=2.0):
        """轮询等待任一标记文本出现在页面，替代长固定 sleep（快且稳）。

        SPA 页渲染时长波动大（实测 8-30s），固定 sleep 要按最坏情况设，
        轮询命中即走，批量场景每词平均省 10s+。
        markers: str 或 list[str]。返回命中的 marker；超时返回 None。
        settle: 命中后再等几秒，让同屏其余组件画完再读 DOM。
        """
        if isinstance(markers, str):
            markers = [markers]
        end = time.time() + timeout
        while time.time() < end:
            body = self.js("document.body ? document.body.innerText : ''", timeout=20)
            if isinstance(body, str):
                for mk in markers:
                    if mk in body:
                        if settle:
                            time.sleep(settle)
                        return mk
            time.sleep(interval)
        return None

    def close(self):
        try:
            ws = _ws_connect(self._browser_ws(), timeout=15)
            ws.send(json.dumps({"id": 1, "method": "Target.closeTarget",
                                "params": {"targetId": self.tid}}))
            time.sleep(0.4)
            ws.close()
        except Exception:
            pass
        try:
            self.ws.close()
        except Exception:
            pass


def probe(port=None, websocket=True):
    """探测 CDP HTTP 端点及真实 WebSocket 握手，返回 (ok, message)。"""
    port = port or _default_port()
    try:
        v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=6))
        if websocket:
            ws = _ws_connect(v["webSocketDebuggerUrl"], timeout=10)
            try:
                ws.send(json.dumps({"id": 1, "method": "Browser.getVersion"}))
                end = time.time() + 10
                while time.time() < end:
                    msg = json.loads(ws.recv())
                    if msg.get("id") == 1:
                        if msg.get("error"):
                            raise RuntimeError(str(msg["error"]))
                        break
                else:
                    raise TimeoutError("Browser.getVersion")
            finally:
                ws.close()
        return True, v.get("Browser", "connected")
    except Exception as e:
        return False, f"CDP {port} HTTP/WebSocket 不通：{e}"


if __name__ == "__main__":
    ok, msg = probe()
    print(("OK " if ok else "FAIL ") + msg)
    sys.exit(0 if ok else 1)
