---
domain: fiverr.com
aliases: [www.fiverr.com]
updated: 2026-08-08
access: blocked
---

# 平台特征

**卖家侧**信源——看的是"卖家正在出售哪些标准化服务、价格带、评价数"，
而不是买家需求单。gig 的评价数可作为累计销量的代理指标。

定位提醒：Fiverr 适合观察"什么任务已经被标准化并卖得动"，不适合当公开买家需求单来源。

# 访问状态

| 日期 | 状态 | 备注 |
| --- | --- | --- |
| 2026-08-08 | ❌ 被挡 | 搜索页与分类页均返回 "It needs a human touch" 人机墙 |

尝试过的入口（都被挡）：
```
https://www.fiverr.com/search/gigs?query=<词>
https://www.fiverr.com/categories/<cat>/<subcat>
```

# 已知陷阱

- 人机墙返回的是正常 HTTP 200 + 一个验证页面，`document.title` 为 "It needs a human touch"。
  **不检查页面内容会误以为拿到了数据。**
- 这类墙 CapSolver 解不了（不是可提交 token 的验证码类型）。见 `references/captcha-strategy.md`。

# 被挡时怎么办

识别即放弃，换信源。想看"标准化服务供给"这一视角，替代信源：
- AppSumo（买断制小 SaaS 的销量与评论）
- Gumroad / Etsy 数字商品（模板类销量）
- Product Hunt（新品与评论区缺口）
