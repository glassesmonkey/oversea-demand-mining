# 增长榜与关键词流水线（v2）

本文件是新任务入口。筛选标准唯一来源为 [screening-rules.md](screening-rules.md)，
产物与状态唯一来源为 [artifacts-and-resume.md](artifacts-and-resume.md)。

## 合同与入口

先固定研究包、来源范围、目标市场/语言、数据窗口、商业模式、当前批次完成信号。
英语默认美国精筛。重叠字段以 SIM 为准；SEM 只补意图和完整 SERP。
只查一个数则使用单项工具；有词表直接进粗筛，不强制采站或重跑历史名单。
读取既有候选/淘汰记录避免重复研究；缺证据可以继续补，不把旧结论扩张为行业结论。

| 阶段 | 工作 | 完成信号 |
|---|---|---|
| 来源发现 | SIM 网站完整关键词表，保留摘要与导出 | 前100/实际全部的范围证明；受限标partial |
| 本地粗筛 | 每词任务、承接、适配与否决理由 | send_sem / hold / reject 与来源记录 |
| 规模分流 | 用词表或 overview_2 的 SIM 规模执行筛选规则 | keep-for-sim / keep-for-serp / 归档 |
| 词簇精筛 | 用 SIM 规模/SW-KD/点击读目标国 Top10 和竞品 | 推荐验证/待验证/淘汰的候选卡 |
| SEM 补数 | 仅补意图标签和完整 SERP 列表 | 绑定正确的原始报告；不覆盖 SIM 字段 |
| 定向补证 | 仅对改变决策的缺口查 SIM 点击/零点击/竞品结构 | 回答该疑问；不补无关指标 |

词表已有规模则不要再开单词概览。SEM 重叠卡片若被采到，只当旁证。
Website Keywords 与 Search Overview 摘要是不同报告，不能拿摘要滚动次数当完整词表证据。

SIM 额度按打开的报告页扣除。规划：

| 页 | 何时打开 |
|---|---|
| Website Keywords（自然+非品牌+点击量降序，前100） | 找词的唯一默认 SIM 页 |
| Search Overview | 仅旧覆盖合同；不要与完整表在同一站连开 |
| 网站表现 / 流量渠道 / 着陆页 / SERP 快照 | 默认不开 |
| 单词 overview_2 | 仅 `keep-for-sim` 缺规模时；不和网站词表连开 |
| dash 打开 | 无可用 sim 标签或确认额度耗尽时一次 |

会话先停在目标报告上，换站只改 `key=`。同页滚动不当新报告。Website Keywords 已有规模/零点击时，不要再查 SIM 单词概览。
官方完整报告字段见 [Similarweb](https://support.similarweb.com/hc/en-us/articles/360010972657-Using-Website-Keywords)。

SEM 官方 Bulk Analysis 支持最多100词，镜像是否开放/如何计费必须实测；未知时使用现有串行入口，
不猜路由、不宣称已经节省额度。单词报告同时得到基础字段和SERP时保存全文，不重复查询同词。

## 可执行路径

以下 DEMAND_SKILL_DIR 是 skill 安装目录，PACK 是本次研究包的实际路径，由调用方设置。
不在研究包编写重复 collector。新找词用 `website_keywords.py` 在已打开的词表页改 `key=`，不要先开搜索概况或网站表现：

```bash
python3 "$DEMAND_SKILL_DIR/scripts/website_keywords.py" --target-id <SIM标签ID> --host example.com --market global --window "Jul 2026" --filters "organic nonbrand" --sort "clicks desc" --scope-confirmed --out "$PACK/artifacts/search_overview"
python3 "$DEMAND_SKILL_DIR/scripts/source_keywords.py" --captures-dir "$PACK/artifacts/search_overview" --out "$PACK/screen/source-keywords-v2"
# 读取来源和 review-template.jsonl，按 screening-rules.md 填写独立 reviews/coarse.jsonl
python3 "$DEMAND_SKILL_DIR/scripts/source_keywords.py" --captures-dir "$PACK/artifacts/search_overview" --reviews "$PACK/reviews/coarse.jsonl" --out "$PACK/screen/source-keywords-v2"
# 词表没有规模时，先补 overview_2，不要直接查 SEM
python3 "$DEMAND_SKILL_DIR/scripts/sw_overview.py" --file "$PACK/screen/source-keywords-v2/keep-for-sim.txt" --out "$PACK/artifacts/sw_overview"
python3 "$DEMAND_SKILL_DIR/scripts/source_keywords.py" --captures-dir "$PACK/artifacts/search_overview" --reviews "$PACK/reviews/coarse.jsonl" --sim-dir "$PACK/artifacts/sw_overview" --out "$PACK/screen/source-keywords-v2"
python3 "$DEMAND_SKILL_DIR/scripts/sem_keywords.py" --file "$PACK/screen/source-keywords-v2/keep-for-sem.txt" --out "$PACK/artifacts/sem_keywords" --checkpoint "$PACK/ledger/sem-checkpoint.json" --market us --target-id <SEM目标标签ID>
python3 "$DEMAND_SKILL_DIR/scripts/source_keywords.py" --captures-dir "$PACK/artifacts/search_overview" --reviews "$PACK/reviews/coarse.jsonl" --sim-dir "$PACK/artifacts/sw_overview" --sem-dir "$PACK/artifacts/sem_keywords" --market us --out "$PACK/screen/source-keywords-v2"
# 人工筛查宽表：keep-for-serp.csv（一词一行，已查字段）。精筛后填写 reviews/opportunities.md
```

旧覆盖合同才用 `so_coverage.py`（Search Overview）。完整表已打开时不要为填 100 行再开摘要卡或 `overview_2`。`keep-for-sim.txt` 非空才补单词概览。
只有捕获部分不算全量完成；来源级进度与候选级进度分别汇报。

SIM 一批结束后（尤其 `quota_exhausted`）：先离线 `source_keywords.py` 更新词表。
`keep-for-sem.txt` 非空时（规模已过门、缺意图/完整 SERP），**同一天**跑
`sem_keywords.py --file keep-for-sem.txt --limit 20`。缺规模的词留在 `keep-for-sim`，等 SIM。
未审词不查 SEM。SEM 一词超时跳过继续，登录/验证码/SEM 额度耗尽才停整批。

## 已在运行的旧包

原 `so_coverage.py` 命令及 GOAL 合同不自动变更。v2在独立输出目录离线读取旧capture，
保留原始文件并生成补采清单；不直接往旧 screen/source-keywords 覆盖新格式。
待采用v2后才切换入口，禁止与旧writer同时采同一平台。不新建第二个waiter。
