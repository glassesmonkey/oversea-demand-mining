# 环境的坑（macOS / Python / 长任务）

单个都是小事，但连着踩会浪费大量时间在"看不出脚本是死是活"上。

## 1. macOS 没有 `timeout` 命令

`timeout 300 python3 foo.py` 在 macOS 直接 `command not found`。

替代：把任务放后台，用 `pgrep` 轮询等它结束。

```bash
python3 -u script.py > run.log 2>&1 &
until ! pgrep -f script.py >/dev/null; do sleep 10; done
tail -5 run.log
```

（`gtimeout` 需要 `brew install coreutils`，不能假设有。）

## 2. Python stdout 缓冲：后台任务看着像死了

管道/重定向时 Python 默认全缓冲，跑了十分钟输出文件还是空的，分不清是卡住还是没输出。

**纪律**：
- 一律 `python3 -u`，或在 `print()` 加 `flush=True`
- 长任务**写日志文件**，不依赖 stdout
- 本 skill 的脚本已经把进度打到 **stderr**，数据走 stdout —— 这样 `python3 x.py > data.json` 拿到的是纯净 JSON，进度照样能看见

（这个坑本轮真踩了：`freelancer.py` 早期版本把进度 print 到 stdout，直接污染了 JSON 输出。）

## 3. 依赖

- `websocket-client`（CDP 用）：`pip3 install websocket-client`
- Python **3.11+**（`config.toml` 用 `tomllib` 解析）

跑 `python3 scripts/check_deps.py` 一次性确认。

## 4. CDP 事件抓包会丢事件

用 CDP `Network` 域抓响应体时，如果你的消息循环是"发一个命令、等 id 匹配的回复"，等待期间收到的**事件消息会被丢弃**。导航场景下 `responseReceived` / `loadingFinished` 恰好在这个窗口里发生，结果就是一条数据都抓不到。

**替代方案**：等页面渲染完，直接读 DOM（`Runtime.evaluate`）。比抓包稳得多，`sw_keywords.py` 就是这么做的。

如果非要抓包，用独立的事件监听循环 + 另一个 WebSocket 连接调 `getResponseBody`。

## 5. 浏览器环境卫生

- 用 `Target.createTarget` + `background: true` 建标签页，**不抢用户焦点**
- 只操作自己建的 tab，**不碰用户已有 tab**
- 任务结束 `close()` 掉自建 tab（本 skill 的脚本都在 `finally` 里做了）
- 连的是用户**真实登录态**的 Chrome（9222）——这既是能拿到 Similarweb 数据的原因，也意味着操作要克制

## 5.5 「连上浏览器」的三个假动作（2026-08-08 实测）

- **chrome-devtools MCP / playwright MCP 连的不是 9222**：它们各自拉起独立浏览器实例，
  **没有用户 cookie**——SimilarWeb 直接跳登录页。别在这上面浪费轮次；
  取登录态数据只认 9222 直连（本 skill 的 `cdp.py`）。
  判据：MCP 的 list_pages 看不到用户已开的标签页 = 它连的是自己的实例。
- **HTTP `/json/new` 端点会前台激活标签页**（抢焦点）。建 tab 只走 WebSocket
  `Target.createTarget {background:true}`，即 `cdp.py` 的路径。
- 固定 sleep 等 SPA 渲染要按最坏情况设（28s+），改用轮询标记文本
  （`cdp.py` 的 `wait_text()`）命中即走，批量场景每词平均省 10s+。

## 6. 网络

出海站点首次超时后，可用 `config.toml` 里的 `proxy_server` 重试一次；仍失败按连接阻塞报告，不要反复重试。

## 7. 其它小坑

- urllib 的默认 UA（`Python-urllib/3.x`）会被一些服务 403（Web.Cafe KD 就是）。`kd.py` 已固定发 `curl/8.4.0`。
- `Date.now()` / `Math.random()` 在某些沙箱脚本环境不可用——本 skill 的脚本不依赖它们。
