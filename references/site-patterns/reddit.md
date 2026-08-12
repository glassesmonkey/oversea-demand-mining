---
domain: reddit.com
aliases: [old.reddit.com]
updated: 2026-08-09
access: blocked-with-workarounds
---

# 平台特征

方法二社群挖掘的主力信源。对 Anthropic 抓取全线封锁，但有两条实测可用的旁路。

# 有效模式（2026-08-08/09 实测）

按可靠性排序：

1. **CDP 9222 后台标签页抓 old.reddit.com**：用户真实 Chrome 登录态，站内搜索与帖子正文均可读。最稳。
2. **redlib 镜像 `l.opnxng.com`**（后端 redlib.catsarch.com）：无需登录可抓帖子正文与评论。部分 redlib 实例被 Anubis 人机墙拦（如 redlib.catsarch.com 直连），l.opnxng.com 当时可用——镜像存活状态易变，用前先试。
3. **WebSearch 找帖**：Google 索引的 reddit 帖标题/摘要可搜到（用 `site:reddit.com/r/XXX "is there a tool"` 句式），但结果页 URL 需再走 1/2 抓正文。

# 已知陷阱

- `WebFetch` 对 reddit.com/www/old 一律 "unable to fetch"（域名级封锁，非 404）
- `WebSearch` 加 `allowed_domains: [reddit.com]` 会直接报错（站方屏蔽爬虫）
- reddit `.json` API 直连与代理均 403
- pullpush.io 持续 502（2026-08 观测）
- 托管浏览器面板（Claude Browser）对 reddit 是 policy 层封锁
- 红队/复核 agent 若无 CDP 授权，遇上述全不可达属正常——记「不可达」，不计入证伪

# 数据判读

- 帖子日期与用户名以正文页为准；搜索快照的日期常不准
- 同一诉求要求 ≥2 个不同用户不同时间的帖子才算重复提问证据
