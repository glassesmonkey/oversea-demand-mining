#!/usr/bin/env python3
"""CDP 标签页助手：连用户已登录的真实 Chrome（默认 9222）。

坑规避（本轮实战）：
- background:true 创建标签页，不抢用户焦点。
- 默认只操作自建 tab，任务结束 close()。
- 仅在用户明确授权具体 target 后，才用 ``Tab.attach_existing(target_id)``；关闭连接时不关闭该 tab。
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
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import config as _config
except Exception:
    _config = None

from websocket import create_connection  # websocket-client


def close_target(target_id, port=None):
    """Close a CDP page from the browser websocket (works even if the page ws is hung)."""
    port = port or _default_port()
    version = json.load(
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=10)
    )
    ws = create_connection(version["webSocketDebuggerUrl"], timeout=10)
    try:
        ws.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Target.closeTarget",
                    "params": {"targetId": str(target_id)},
                }
            )
        )
        while True:
            message = json.loads(ws.recv())
            if message.get("id") == 1:
                return message
    finally:
        ws.close()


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
        self.owns_target = True
        if wait_after_create:
            time.sleep(wait_after_create)
        self.ws = self._connect_page(self.tid, connect_timeout)
        self.msg_id = 0
        self._network_response_sequence = 0
        self._network_responses = []

    @classmethod
    def attach_existing(cls, target_id, port=None, connect_timeout=30):
        """Attach to one explicitly authorized existing page without taking ownership.

        The caller must bind the target to the expected host before any navigation.
        ``close()`` only closes this websocket; it never closes the user's tab.
        """
        obj = cls.__new__(cls)
        obj.port = port or _default_port()
        target = obj._existing_page_target(str(target_id))
        obj.tid = target["id"]
        obj.owns_target = False
        obj.ws = obj._connect_page(obj.tid, connect_timeout)
        obj.msg_id = 0
        obj._network_response_sequence = 0
        obj._network_responses = []
        return obj

    # ---- 连接管理 ----
    def _browser_ws(self):
        v = json.load(
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=10)
        )
        return v["webSocketDebuggerUrl"]

    def _new_target(self, url):
        ws = create_connection(self._browser_ws(), timeout=30)
        ws.send(json.dumps({"id": 1, "method": "Target.createTarget",
                            "params": {"url": url, "background": True}}))
        try:
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    return m["result"]["targetId"]
        finally:
            ws.close()

    def _targets(self):
        return json.load(
            urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/json/list",
                timeout=10,
            )
        )

    def _existing_page_target(self, target_id):
        for target in self._targets():
            if target.get("id") == target_id and target.get("type") == "page":
                return target
        raise ValueError(f"CDP page target not found: {target_id}")

    def _connect_page(self, target_id, connect_timeout):
        return create_connection(
            f"ws://127.0.0.1:{self.port}/devtools/page/{target_id}",
            timeout=max(1, connect_timeout),
        )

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
            self._capture_network_response(m)
            if m.get("id") == mid:
                return m
        raise TimeoutError(method)

    def _capture_network_response(self, message):
        """Keep a bounded, header-free audit of CDP Network responses."""
        if message.get("method") != "Network.responseReceived":
            return
        params = message.get("params")
        response = params.get("response") if isinstance(params, dict) else None
        if not isinstance(response, dict):
            return
        self._network_response_sequence += 1
        self._network_responses.append(
            {
                "sequence": self._network_response_sequence,
                "url": str(response.get("url") or "")[:4000],
                "status": response.get("status"),
                "status_text": str(response.get("statusText") or "")[:200],
                "resource_type": str(params.get("type") or "")[:100],
                "mime_type": str(response.get("mimeType") or "")[:200],
                "protocol": str(response.get("protocol") or "")[:100],
            }
        )
        if len(self._network_responses) > 5000:
            del self._network_responses[:-5000]

    def enable_network(self):
        """Enable response-status observation without retaining headers or bodies."""
        return self.send("Network.enable")

    def network_response_cursor(self):
        return self._network_response_sequence

    def network_responses_since(
        self,
        cursor,
        *,
        host=None,
        path_contains=None,
        status=None,
    ):
        """Return sanitized responses after a cursor, with optional filters."""
        expected_host = str(host or "").casefold().rstrip(".")
        results = []
        for row in self._network_responses:
            if row["sequence"] <= cursor:
                continue
            split = urllib.parse.urlsplit(row["url"])
            observed_host = str(split.hostname or "").casefold().rstrip(".")
            if expected_host and observed_host != expected_host:
                continue
            if path_contains and path_contains not in split.path:
                continue
            if status is not None and row.get("status") != status:
                continue
            results.append(dict(row))
        return results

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
        if getattr(self, "owns_target", False):
            try:
                ws = create_connection(self._browser_ws(), timeout=15)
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


def probe(port=None):
    """探测 CDP 是否可用，返回 (ok, message)。"""
    port = port or _default_port()
    try:
        v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=6))
        return True, v.get("Browser", "connected")
    except Exception as e:
        return False, f"CDP {port} 不通：{e}"


if __name__ == "__main__":
    ok, msg = probe()
    print(("OK " if ok else "FAIL ") + msg)
    sys.exit(0 if ok else 1)
