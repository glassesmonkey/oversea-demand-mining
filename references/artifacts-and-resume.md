# 产物与续跑（v2）

## 研究包

代码、规则只放 skill；每次运行的证据放调用方包，不修改密钥或现有活动任务。

```text
<pack>/
  artifacts/search_overview/<host>/runs/<capture-id>/capture.json + 原始证据
  artifacts/sem_keywords/runs/<capture-id>/capture.json + report.raw.txt
  screen/source-keywords-v2/
    runs/<run-id>/             # 每次离线筛选保留完整快照
    source-keywords.jsonl/csv  # 最近一轮视图，每条原始来源均保留
    capture-ledger.jsonl       # 每份采集的范围/完整性，包括空表
    keyword-ledger.jsonl       # 去重查询实体，包含所有 source_record_id
    review-template.jsonl      # 新词待语义粗筛；不要覆盖人工 reviews 文件
    keep-for-sim.txt           # 粗筛通过但缺 SIM 规模，补 overview_2 或词表规模
    keep-for-sem.txt           # 规模已过门、尚无 SEM 意图/完整 SERP；补充队列，不是精筛门
    keep-for-serp.txt          # SIM 规模过门，待人工精筛；不是推荐名单；不等 SEM
    keep-for-serp.csv          # 过门词一词一行，已查 SIM/SEM 字段摊平，给人筛查；Excel 可直接打开
    backfill-hosts.jsonl       # 旧/部分采集需补完整表的主机及原因
    summary.json
  reviews/coarse.jsonl         # 模型粗筛（独立于自动生成的视图）
  reviews/opportunities.md     # 人可读候选卡，包含 recommend_validation/hold/reject
  ledger/sem-checkpoint.json   # SEM 自己的停止/恢复状态
  ledger/checkpoint.json       # SIM 旧覆盖 checkpoint，SEM 不读它
```

采集记录：source_host、report_type、keyword/host、国家、设备、显示窗口、采集时间、最终 URL、
原始路径/hash、实际字段、缺失字段、报告绑定和完整性。原始表中额外字段保留在 raw_record。
生成视图先写快照再原子替换；原始采集追加到 runs，不覆盖。
关键词规范化只统一 Unicode/大小写/空白，不删除 +/# 等有意义字符。

## 前 100 词的真实完成信号

- 目标是正确站点、已固定筛选和排序下的前 100 个词；不足则实际全部。超过100时只宣称前100。
- 优先 Website Keywords 的完整导出，其次有表头/行标识的表格采集。Search Overview 摘要不是完整报告。
- 记录 scope、reported_total、captured_count、filters、sort、stop_reason、completeness。
  `complete` 需要明确 scope_matches 和前100唯一行，或明确总数不足100且全部得到。
- 仅采5行、达到滚动次数上限、没有完整报告入口/权限、途中绑定失败/429：`partial`。
  不从全站自然关键词数推断当前过滤表总数，不从滚动没新增就推断表结束。
- 原生 summary collector 保存逐段快照并标 partial，不能假称实现完整 Website Keywords 导出。
  使用 `website_keywords.py --import-json` 导入已从当前完整表获得的结构化快照；导入包包括
  report_type=website_keywords、host、source_host、final_url、market、window、filters、sort、
  keywords、scope_matches=true、reported_total（可空）、evidence_files（导出/逐段原始证据路径）。
  最终 URL 要绑定目标域名，表格证据与解析行须能复核；导入校验不等于线上入口验证。
- 旧 captured 保留原义并标 `legacy_unverified`，自动加入补采清单，不重写旧账本。

## 粗筛记录接口

每行 `keyword`、`decision=send_sem|hold|reject`、`reason`、`source_record_ids`。
send_sem 还必须有 `audience`、`task`、`output`、`landing_type`、`model=saas|paid_tool|ads|affiliate|trend`。
可带 `cluster_id`、`volume_exception_reason`（仅 ads/trend 的趋势证据，工具无例外）。
来源 ID 必须存在且属于同词；脚本拒绝无效理由/来源。补充长尾保留在候选卡，不混进独立门槛队列。

量级门槛字段是 `sim_volume`（SIM 规模）。决策 KD/CPC 用 SIM。SEM 记录 `kind=captured|no_data|stop`、
`report_bound`、`intent`、`serp_text`、`serp_links` 以及报告里顺带出现的量/KD/CPC；后三者不覆盖 SIM、
不接入分流。绑定错误不接入筛选；SEM 当前国家库与请求一致，全球卡单独解析。

## 独立续跑

每个平台一个写入者、一张查询标签；使用 provider lock 防止同平台重复运行。
SIM 和 SEM 分别有队列、checkpoint。SIM 等待不阻止 SEM 读取 `keep-for-sem`
（规模已过门、缺意图/完整 SERP）。缺规模的词留在 `keep-for-sim`，不进 SEM。
精筛读 `keep-for-serp`，不等这份 SEM。
SIM `quota_exhausted` 之后若 `keep-for-sem.txt` 仍有未查词，当天必须跑一批 SEM，
不能把 SEM 日额度留到 SIM 恢复。未审（`needs_task_review`）不得进 SEM。
明确 SIM/SEM 的 `quota_exhausted` 才设下一北京时间日期；login_required/trial_ended/requires_intervention
等需介入，恢复后显式重试，不假定次日自动好。一次可执行批次后退出，不启动 waiter/轮询。

`sem_keywords.py --file ... --out <pack>/artifacts/sem_keywords --checkpoint <pack>/ledger/sem-checkpoint.json
--market us --target-id <SEM标签>`：逐词持久化；同词/国家已有有效结果默认复用，`--refresh` 才重查。
`--check-gate` 完全离线；`--retry-intervention` 表示调用方确认该阻塞已解除，不是绕过登录/验证码。
`timeout_or_unrecognized` / 单词绑定失败：该词记 skip 后继续本批，不写 SEM 日历门；下次批次可重试。
SEM 额度耗尽、登录墙、验证码、跨主机才停整批。不是 no_data。

`so_coverage.py --v2` 不修改 GOAL；部分采集进入独立 backfill 视图，不能当完整覆盖。
不带 --v2 的旧运行器保留既有 goal/日历行为以兼容在途任务；仅旧合同使用。

## 完整表实时采集

已在镜像中打开并核对完整 Website Keywords 报告时，可以运行：

```bash
python3 "$DEMAND_SKILL_DIR/scripts/website_keywords.py" --target-id <SIM标签ID> --host example.com --market global --window "Jul 2026" --filters "organic nonbrand" --sort "clicks desc" --scope-confirmed --out "$PACK/artifacts/search_overview"
```

调用方先核对上述窗口/过滤/排序，才可传 --scope-confirmed；有当前过滤表的明确总数时传
--reported-total N（不是全站关键词总数）。已在 Website Keywords 时采集器改 hash `key=`
换站，满 100 个 unique 或表头 `关键词 (N)` 停滚；不要全局 Quick Search，也不要等网站表现。
缺少表头、未知总数、限流、绑定改变均保存 partial。若词表未绑定，保留 partial 与补采项，
不能宣称采全。SEM 已验证单词采集；批量入口与完整 SERP 区块仍按实际可见性处理。
