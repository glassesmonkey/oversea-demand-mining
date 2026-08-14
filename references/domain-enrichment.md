# 收银台榜单域名重筛

## 目标与边界

这个流程回答“网站当前卖什么、证据是否足够判断”，不回答“值不值得做”。
Builder 适配、下注级别和 go/no-go 仍由方法论文档裁决。

收银台入站榜是候选雷达：访问托管结账页不等于付款完成，也不说明收入归属。尤其是
餐厅、票务、预约、学校/政府缴费，Stripe 流量可能代表商户代收 GMV。

## 两层重筛

### 1. 已知域名

世界知识只用于节省打开网站的成本。只有对当前产品高置信度、且明显属于大平台、支付
通道、实体交易、高风险行业或重运营业务时，才可快速分类；记录知识来源、置信度和原因。

小站、新站、近年快速变化的产品，以及 `app.` / `pay.` / `booking.` 子域名，都应至少
读取当前 title/description。行业标签经常错配，不能单独作为淘汰依据。

### 2. 未知域名

运行：

```bash
python3 scripts/enrich_domains.py INPUT \
  --signal-type hosted_checkout_referral_traffic \
  --out ./enriched.json
```

脚本先用 HTTP 采集 title、description、H1、canonical、CTA 和 pricing 链接。出现下列
任一情况时，状态为 `needs_browser`：

- title/description/H1 不足以说明产品；
- 只有 Home/Welcome 等通用标题；
- JS 空壳；
- 401/403/429/503 或人机页；
- 网站无法连接。

随后仅对这些站使用真实 Chrome 后台补采：

```bash
python3 scripts/enrich_domains.py INPUT \
  --signal-type hosted_checkout_referral_traffic \
  --cdp-fallback \
  --out ./enriched.json
```

浏览器仍无法确认时标记 `manual_review`，不能淘汰。

## 数百至数千站：一个主任务，磁盘台账分批处理

不要让用户手动切表，也不要把多个独立会话的记忆当作进度真值。完整输入只初始化一次：

```bash
python3 scripts/domain_pipeline.py run INPUT \
  --run-dir ./runs/stripe-checkout \
  --signal-type hosted_checkout_referral_traffic \
  --chunk-size 50
```

运行目录固定保存：

```text
manifest.json          输入 SHA-256、清洗统计、固定 chunk_size 和浏览器尝试上限
seeds.jsonl            有序唯一域名真值
batches/               不可变输入批次
http/                  每个 HTTP 批次的原子结果
browser/               每个域名的原子浏览器结果
browser_attempts/      浏览器异常的逐次原子尝试记录
browser_session_failures/ CDP/Tab 会话级失败记录；原队列保持不变
browser_queue.jsonl    尚未浏览器复核的明确队列
review_tasks/          模型一次只读取一个紧凑批次
reviews/               accept 校验后的事实粗分类结果
summary.json           可跨会话读取的当前进度
final.json             只有完整流程才能生成
```

HTTP 进程中断后，重跑同一条 `run` 命令即可；已有且结构有效的批次不会再次访问。输入文件
内容变化、批次数量漂移或已有结果损坏时会拒绝混跑，而不是悄悄覆盖。

HTTP 完成后，只处理 `browser_queue.jsonl`：

```bash
python3 scripts/domain_pipeline.py run INPUT --run-dir ./runs/stripe-checkout \
  --cdp-fallback --browser-limit 50 --max-browser-attempts 2
```

`--browser-limit 50` 让一次浏览器工作保持有界；重复运行会从下一个未完成域名继续。每站
结束即落盘，所以中断不会重做前面已经确认的站。导航或 CDP 异常会先写入
`browser_attempts/` 并保持 pending，下一次 `run` 自动重试；默认连续两次失败后才固化为
带 `browser_error` 的 `manual_review`。页面成功打开但证据仍不足时直接进入 `manual_review`，
因为重复打开同一内容不会增加证据。若 CDP 连接、Tab 创建或启用在处理域名前整体失败，
则写入 `browser_session_failures/`，本轮返回未完成且原队列不变；恢复浏览器后重跑即可继续。
尝试上限写入 `manifest.json`，续跑不能静默改变。

证据队列完成后，主任务循环处理紧凑语义批次：

```bash
python3 scripts/domain_pipeline.py next ./runs/stripe-checkout --out /tmp/review-task.json
# 按 task 的 required_fields 生成 /tmp/review-result.json
python3 scripts/domain_pipeline.py accept ./runs/stripe-checkout /tmp/review-result.json
```

`accept` 要求批次内每个域名恰好出现一次。`classified` 必须填写 product、buyer、job、
input_output、payment_semantics 和 confidence；证据不足则写 `manual_review` 与原因。评分、
推荐和 go/no-go 字段会被拒绝，因为这个阶段只重建事实。

最后运行：

```bash
python3 scripts/domain_pipeline.py check ./runs/stripe-checkout
python3 scripts/domain_pipeline.py export ./runs/stripe-checkout --out ./stripe-final.json
```

`check` 只有在 HTTP、浏览器队列、全部模型批次和覆盖守恒都完成时才退出 0；未完成退出 1，
台账损坏退出 2。`export` 默认拒绝导出部分结果，避免把中间态误报成“几千站筛完”。

## 判读顺序

Title/description 只能判断领域。决定是否进入方法论精筛前，至少重建这些事实：

1. `product`：当前实际产品；
2. `buyer`：谁付款；
3. `job`：用户在什么时刻完成什么任务；
4. `input/output`：用户提交什么、得到什么；
5. `payment_semantics`：软件收入、实体商品、服务费、平台代收 GMV 或未知；
6. `evidence_status`：metadata_clear / browser_confirmed / needs_browser / manual_review。

如果元信息只能说明“AI Personal Stylist”，但无法区分一次性自拍报告、人工顾问、服装
导购、虚拟试衣或企业 SaaS，就还不能进入机会判断。

## 覆盖率纪律

每轮必须汇报：

- 原始行数；
- 重复表头；
- 非法行；
- 重复域名；
- 有效唯一域名；
- metadata_clear；
- browser_confirmed；
- needs_browser / manual_review；
- silent_drop（必须为 0）。

只有 `valid_unique == records_out` 且 `silent_drop == 0` 时，才能说“全量粗筛完成”。
`needs_browser` 是尚未完成的浏览器队列；`manual_review` 是已经尝试补证据但仍未决的明确
结果。两者都不能当作淘汰项。

大名单还必须同时满足：

- `http_completed_batches == http_total_batches`；
- `browser_pending == 0`；
- `review_records == valid_unique`；
- `workflow_complete == true`。

其中浏览器已经检查但仍无法确认的站会变成 `manual_review`，它是有记录的未决事实，不是
静默丢失；只要在模型粗分类台账中明确保留原因，仍可完成覆盖守恒。

## 安全与环境卫生

- 普通 HTTP 只读取 HTML，限制响应大小，不下载文件；拒绝本地/私网地址和不安全重定向。
- CDP 只创建 `background:true` 的自建标签页，不读取用户已有 tab，结束时关闭。
- 不提交表单、不登录、不购买、不发消息。
- 被拦截就保留为待确认；不为批量域名重筛解验证码。
