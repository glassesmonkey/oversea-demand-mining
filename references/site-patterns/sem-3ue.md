---
domain: sem.3ue.co
aliases: []
updated: 2026-09-07
access: login-required
---

# 平台特征

SEMrush 的付费镜像入口。登录态绑定用户授权的持久 Chrome 标签。证据必须保存
`source_host=sem.3ue.co`、请求 URL、最终 URL、原始正文和采集时间，不能与官方
`semrush.com` / `zh.semrush.com` artifact 混写。

# 有效模式

2026-08-19 已验证：在 `https://sem.3ue.co/home/` 顶栏 `data-test=searchbar_input`
（占位「输入网站或关键词」）输入词，点 `data-test=searchbar_search_submit`（「分析」），
同主机进入 `/analytics/keywordoverview/?q=<keyword>&db=us`。页头为
`关键词概览:` + 目标词，可见搜索量、关键词难度、全球搜索量、意图、CPC、SERP。

当前报告的 `q=` 已是目标词时，不得再次提交搜索。

# 风控纪律

- 可通过 Dashboard「打开」或新建 Chrome 标签进入 `sem.3ue.co`，也可复用已有标签。允许在 Dashboard 选择节点。
- 单标签串行，禁止并行查询。相邻完整 Keyword Overview 之间停留 35–55 秒。按排期队列查到清空或明确额度耗尽为止，不再硬性限制每批 3 词。Dashboard「API 今日配额 0%」= 已用 0%、额度可用。
- 禁止并发、禁止多标签、禁止官方主机链接（侧栏营销链到 `zh.semrush.com` 即停）。
- 不要 `about:blank` 清会话。不要用 hash 导航换词。换词只走顶栏搜索。
- 离开 `sem.3ue.co`、登录墙、验证码、显式额度耗尽文案立即停止。`1/1,000` 用量分数单独不是停机条件。

# 已知陷阱

- 页面顶部和「关键词概览:」后都会出现目标词；解析市场/设备/日期必须从「关键词概览:」之后取。
- SEMrush 没有 Similarweb 的可分配点击和零点击。搜索量不能当成点击，KD 不能写成 SW-KD。
- 页上 `1/1,000` 是工具用量显示，单独不能解释为已耗尽。
- Similarweb 日历门不得挡住 SEMrush 采集；两套额度分开记账。
  SIM 当日耗尽后，`keep-for-sem.txt` 非空就必须当天跑 SEM，避免 SEM 日额度空转。缺规模的词不查 SEM。

## v2 采集入口

`sem_keywords.py` 复用本平台 UI 工具，保存成功原始正文及每次查询指标。
报告整页保存。决策只用意图和完整 SERP 列表；量/KD/CPC 若出现则当旁证，见 screening-rules.md。
不读 SIM 日历门，SEM 独立 checkpoint、缓存及单 writer 锁；批量 UI 未实测前不猜路由。
一词超时跳过继续；SEM额度/登录/验证码才停整批。
