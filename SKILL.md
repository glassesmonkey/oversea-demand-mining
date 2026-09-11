---
name: oversea-demand-mining
description: 发现海外需求，采集并保存来源词表，进行关键词粗筛、SEM 独有字段补充和 SERP 精筛，交付可追溯的候选建议。用于增长榜或竞品找词、已有词表筛选、查询搜索量和难度、收款及付费任务证据、收入量级估算和采集续跑。SaaS 核心词以 SIM「规模」至少 3000 为硬门槛；重叠字段以 SIM 为准，SEM 只补意图和完整 SERP。支持单项查询，不自动扩展为立项或网站优化。
metadata:
  short-description: 海外需求证据采集、关键词筛选与可解释的候选建议
---

# oversea-demand-mining

## 交付与边界

给用户一份能解释「来源、需求、入围或淘汰原因、反证、待验证项」的候选建议。
最终开发立项由用户决定；不要以采了多少站、额度用完或脚本通过替代完成信号。
不强制产出推荐项，不做当前网站优化，不把本次任务自动升级为持续 goal。

按请求选择模式：

- **单项查询**：只采用户要求的指标或证据，保存来源、口径与限制。
- **需求筛选**：先读 [增长榜与关键词流水线](references/growth-list-keyword-pipeline.md)、
  [筛选规则](references/screening-rules.md)、[产物与续跑](references/artifacts-and-resume.md)。
  已有关键词或词表可从粗筛进入，不必先查网站。
- **旧覆盖任务**：已有运行器、goal 和账本按原合同续跑；仅在显式采用 v2 时启用新版完整性验收。
  不自动更改在途任务，不从旧 `captured` 推断已完整采到前 100 词。

## 默认分工

**SIM 网站词表 → 本地任务粗筛 → SIM 规模门槛 → 词簇精筛 → SEM 只补意图/完整 SERP → 候选卡。**

SIM = Similarweb（镜像 `sim.3ue.co`）；SEM = Semrush（镜像 `sem.3ue.co`）。
新找词任务用 `website_keywords.py`：会话停在 Website Keywords，换站只改 hash `key=`（自然+非品牌，前100）。一站一张；不要网站表现、着陆页、overview_2。`so_coverage.py` / Search Overview 仅旧覆盖合同。
重叠字段和门槛只写在 [筛选规则](references/screening-rules.md)：SIM 有的以 SIM 为准。
词表已有规模则不要再开单词概览；缺规模的 `send_sem` 词才进 `keep-for-sim` 补 overview_2。
规模过门即可精筛，不等 SEM。`keep-for-sem` 只补意图和完整 SERP 列表。
SIM 当日额度耗尽后，若 `keep-for-sem.txt` 非空，**当天立刻跑一批 SEM**；
`keep-for-sim.txt` 里缺规模的词等 SIM 恢复。
未审词不得查 SEM。何时打开哪一页只写在 [增长榜与关键词流水线](references/growth-list-keyword-pipeline.md)。

- 来源站点击、SIM 规模、SIM 点击量、SW-KD、SEM 独有字段分别保存，不互相填空。
- 精筛与收益使用同一目标国家。英语默认美国，其他市场显式指定。
- 未查、无数据、部分采集、登录失效、额度耗尽分别记状态；未知数不改成 0 或 <50。
- 先保存原始数据，再做筛选；品牌词、Paid-only、淘汰词也保留证据。

## 工具与按需参考

脚本位于本目录 `scripts/`。Grok/Claude 的安装路径与 Codex 指向同一份 skill。
先用实际执行采集的解释器运行 `scripts/check_deps.py`；登录态采集使用现有 CDP 工具。
密钥留在包外，未经授权不复制或修改配置，不回显敏感值。

| 任务 | 工具 | 先读 |
|---|---|---|
| 完整网站词表、导入与完整性 | `website_keywords.py` | 产物与续跑、`site-patterns/sim-3ue.md` |
| 网站搜索摘要、完整性记录 | `sw_search_overview.py` / `so_coverage.py --v2` | 流水线、`site-patterns/sim-3ue.md` |
| 词表粗筛和门槛合并 | `source_keywords.py` | 筛选规则、产物与续跑 |
| SEM 指标、原始 SERP、独立续查 | `sem_keywords.py`，复用 `sem_3ue_ui.py` | `site-patterns/sem-3ue.md` |
| SIM 词族、单词规模/点击/零点击 | `sw_keywords.py` / `sw_overview.py` | `site-patterns/similarweb.md`、`data-pitfalls.md` |
| 收银台入站、竞品 referral | `sw_referrals.py` | `site-patterns/similarweb.md` |
| 哥飞 KD 与前十盘面旁证 | `kd.py` | `data-pitfalls.md` |
| 外包任务、买家花费 | `freelancer.py` / `guru_pph.py` | 对应 `site-patterns/` 平台文档 |
| 广告收入量级、自有系数 | `revenue_model.py` / `calibrate_adsense.py` | `references/revenue-estimation.md` |
| 采集受阻、验证码检测 | `captcha.py` / `fact_cache.py` / `cdp.py` | `references/env-pitfalls.md`、`references/captcha-strategy.md` |
| 方法三证据完整性 | `validate_evidence.py` | 只校验 scoped_saturation，不替代预算/需求验证 |

上表 `site-patterns/`、`data-pitfalls.md` 均在 `references/` 下。
验证码付费处理仍须遵守既有授权；不要为等次日额度反复唤醒或轮询。
数据 stdout、进度 stderr。查询结果连同成功原始证据保存到调用方研究包，不写入 skill。
