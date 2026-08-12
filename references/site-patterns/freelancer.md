---
domain: freelancer.com
aliases: [www.freelancer.com]
updated: 2026-08-11
access: ok
---

# 平台特征

**公开 API，无需登录、无需浏览器、无反爬**——本类信源里最稳的一个，应作为付费任务采集的主力。
证据密度远高于 Guru / PeoplePerHour。买家全球分布，印度/中东占比高，预算普遍偏低（大量 INR 计价）。

# 有效模式

技能标签列表（约 3,400 个）：
```
https://www.freelancer.com/api/projects/0.1/categories/?job_details=true&lang=en
```

按技能标签拉活跃项目：
```
https://www.freelancer.com/api/projects/0.1/projects/active/?jobs[]=<SKILL_ID>&limit=100&offset=0&full_description=true&job_details=true&user_details=true
```

单项目详情（仅对入围项做 buyer enrichment）：
```
https://www.freelancer.com/api/projects/0.1/projects/<PROJECT_ID>/?full_description=true&job_details=true&user_details=true
```

详情对象就是 `response.result`；不要误读为 `response.result.project`，也不要传
字符串形式的 `compact=false`。buyer 字段优先 `owner_id_new`，fallback `owner_id`。
匿名访问时它们可能 present-but-null：此时只能输出 typed
`buyer_identity_unavailable`，`None` 绝不能参与 hash 或 distinct-buyer 统计。

常用技能 id：`55` Excel、`36` Data Processing、`158` PDF、`39` Data Entry。
用 `freelancer.py --list-skills | grep -i <关键词>` 找 id。

# 已知陷阱

- **`query` 参数不可用**：松散匹配，相关性极差，返回一堆无关项目。必须用 `jobs[]` 技能过滤。
- **`result.jobs` 是 dict 不是 list**：技能列表接口返回的是「按分类 id 分组的 dict」，
  要遍历 `.values()` 再展开。当 list 解析会直接 `AttributeError`。
- **偶发 SSL EOF 断连**：`ssl.SSLError: UNEXPECTED_EOF_WHILE_READING`。单标签失败要跳过继续，
  别让一个标签的抖动中断整轮采集。
- 活跃列表没有可靠 buyer identity；`--enrich-buyers` 只对入围项逐个读详情，使用本地私有 salt 生成稳定 HMAC key，原始 owner 字段不输出。identity 为 null 时不伪造 group。
- 冷门技能标签活跃单可能只有 0-5 条；要凑样本量需要拉很多标签。

# 采集经验

2026-08 三轮实测：94 个技能标签拉到 1,354 条（去重后）。冷门标签（音乐/服装/家谱/专利等）
基本是审美/创作/判断型任务，工具化空间稀薄；数据处理/Excel/自动化类标签信号密度最高。
