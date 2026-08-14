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
`needs_browser` 和 `manual_review` 是未完成队列，不是淘汰队列。

## 安全与环境卫生

- 普通 HTTP 只读取 HTML，限制响应大小，不下载文件；拒绝本地/私网地址和不安全重定向。
- CDP 只创建 `background:true` 的自建标签页，不读取用户已有 tab，结束时关闭。
- 不提交表单、不登录、不购买、不发消息。
- 被拦截就保留为待确认；不为批量域名重筛解验证码。
