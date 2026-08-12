---
domain: guru.com
aliases: [www.guru.com]
updated: 2026-08-11
access: ok
---

# 平台特征

付费任务平台，规模小（全站活跃单只有 **200-300 条**，可全量拉）。买家以美国为主。

**独特价值：卡片自带买家历史花费**（如 `10,301 Spent`）与报价数（`8 Quotes Received`）——
这是方法论要的「预算证据」，Freelancer 的列表页给不了。适合做单个买家的深挖，
不适合当批量聚类主力（60%+ 是营销/写作/整站开发）。

# 有效模式

```
https://www.guru.com/d/jobs/                     # 第 1 页
https://www.guru.com/d/jobs/pg/<N>/              # 第 N 页（全量约 13 页）
https://www.guru.com/d/jobs/skill/<slug>/        # 按技能，如 data-entry
```

卡片选择器：`.record.jobRecord`，`innerText` 里含发布时间、标题、预算、描述、技能标签、
买家名/国家/历史花费/好评率。

任务详情链接必须取 `.jobRecord__title a[href^="/jobs/"]`，形如
`/jobs/<slug>/<numeric-id>&SearchUrl=search.aspx?`，输出前去掉 `&SearchUrl` 并转为
`https://www.guru.com/jobs/<slug>/<numeric-id>`。`/d/jobs/c/...` 与 `/d/jobs/l/...`
分别是分类和地区筛选链接，不能作为证据 URL。

`guru_pph.py --guru-pages 13` 已封装，并把 `buyer_spent` / `quotes` 解析成结构化字段。

# 已知陷阱

- **`/d/jobs/category/<x>/<y>/` 是 404**——凭直觉猜的路径会白跑一趟。正确的是上面三种。
- 用 `a[href*="/d/jobs/"]` 会确定性抓到分类/地区而非任务详情；Python 侧还要按 job URL grammar 二次校验。
- 无反爬，但用 CDP 后台标签页读 DOM 最省事（页面是服务端渲染，也可以直接 HTTP 拉）。
- 有些老帖（2019-2021 发布）仍在活跃列表里，注意看发布日期再算"近期买家数"。
