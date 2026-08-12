---
domain: upwork.com
aliases: [www.upwork.com]
updated: 2026-08-08
access: blocked
---

# 平台特征

付费任务平台里买家质量最高的之一（美欧为主、预算高于 Freelancer）。**但当前被反爬挡住。**

# 访问状态（重要：会变）

| 日期 | 状态 | 备注 |
| --- | --- | --- |
| 2026-08-07 | ✅ 可用 | CDP 后台标签页抓 `/nx/search/jobs/` 搜索页正常，22 个查询全部拿到数据 |
| 2026-08-08 | ❌ 被挡 | 全部查询返回 Cloudflare "正在进行安全验证"（Managed Challenge），24/24 失败 |

**教训：反爬会随时收紧，任何单一平台都不能当作稳定信源。** 采集设计要能在某一路信源
失效时继续跑完其余部分，而不是整轮报废。

# 有效模式（在没被挡的时候）

```
https://www.upwork.com/nx/search/jobs/?q=<查询>&sort=recency&per_page=20
```
卡片：`article` / `[data-test="JobTile"]`，读 `innerText`。

# 已知陷阱

- 挡住时页面标题是「请稍候…」，正文是 Cloudflare 安全验证文案，`article` 数为 0——
  **返回 0 条不代表没数据，要先确认是不是被挡了**。盲目重试没有意义。
- 这是 **Cloudflare Managed Challenge，不是 Turnstile 小组件**，CapSolver 解不了。
  见 `references/captcha-strategy.md`。

# 被挡时怎么办

1. 换用真实登录态的 Chrome profile 手动打开看看能否自然通过（人在场时的正常浏览通常没问题）
2. 仍不行 → 标记为 blocker，**换信源**（Freelancer API / Guru），不要硬刚
3. 更新本文件的「访问状态」表格，记下观测日期
