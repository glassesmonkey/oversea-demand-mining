---
domain: sim.3ue.co
aliases: []
updated: 2026-09-10
access: login-required
---

# 平台特征

Similarweb Web Intelligence 的付费镜像入口。使用真实 Chrome 的独立镜像登录态；数据仍按
Similarweb 页面字段口径记录，证据必须同时保存 `source_host=sim.3ue.co`、请求 URL、最终 URL、
原始正文和采集时间，不能与官方站 artifact 混写为同一来源。

# 有效模式

2026-08-17 已验证 `https://sim.3ue.co/#/activation/home` 在 CDP 9222 后台标签页中保持同域，
显示已登录用户和网站分析/关键词研究入口，无登录墙或验证码。未选站时直接拼
websiteanalysis hash 可能只渲染外壳。已在 Website Keywords 上换站只改 hash `key=`，
不要全局 Quick Search（QS 会重置到网站表现并整页扣额度）。额度读 Dashboard tooltip
`used/limit`。镜像按**打开的报告页**扣当天额度，不是按关键词行数。

每站只加载 **1 张目标报告**。找词默认留在 Website Keywords
（`#/organicsearch/pageAnalysis/website-keyword-v2/`，自然+非品牌+点击量降序，前100）。
旧覆盖合同仍用 Search Overview。不要同一站再开另一张。

禁止把「网站表现」当成选站成功条件或目标报告。Quick Search 若把 `key=` 绑在
Search Overview 或 Website Keywords 上，视为已选站，不得等待或 `Page.reload`
进网站表现。已在目标报告且 `key=` 已绑定则零点击、禁止再 Quick Search。
未在目标报告时，Search Overview / Traffic Channels 必须点左侧精确可见菜单
「搜索」或「流量来源渠道」，不得 `Page.navigate`，也不得点「查看搜索概况」营销 CTA。
每次采集仍须验证最终 URL 为 `sim.3ue.co`、正文绑定目标域名。

# 风控纪律

- 单后台标签页、串行执行；报告之间随机停留 35–55 秒。
- `dash.3ue.co` 的“API 今日配额”只在报告出现 `no_data`、空白、超时、选站失败或额度文案
  时只读复核，不在每个成功报告前后刷新。「API 今日配额 0%」表示已用 0%、额度可用，不得记为
  耗尽，也不得把该 0% 记为 `semantics=unknown`。其他裸百分比（含 100%）仍记
  `semantics=unknown`，不得猜测。2026-09-10 实测进度条 innerText 可为 `0%`/`2%`，
  真实已用/上限在 **hover tooltip**（`10 / 10000`、`180 / 10000`），约 1 分钟延迟。
  计量必须 hover `nb-progress-bar` 读分数，不能把 0% 当成未消费。允许点击 Dashboard「打开」、新建标签、在 Dashboard 选择节点。
  连续候选小站 `no_data` 时只在连续段首站与断路阈值站复核，
  中间站不重复刷新 Dashboard；任何其他异常仍立即复核。“今日配额已经耗尽”等提示可能位于
  订阅卡片外的消息区，因此显式耗尽检测必须覆盖全页可见文本，而卡片字段仍只从 Similarweb
  卡片读取。
- 客服 2026-08-17 建议当前优先节点 5，但这只是优选，不是唯一许可节点。一批开始时可只读/校验
  一次 Similarweb 节点选择器；不得借此轮询或刷新配额卡。节点 5 不可用或命中已归因 429 时，
  其他当前可见的 X1 PRO 全球版节点可以作为有界备选。若节点 5 暂时不在可见列表，预检保留
  当前可读节点并记录，不因优选缺席停止整批。
- 网站报告在同一已验证镜像标签页中串行换站。已绑定目标报告则禁止 Quick Search。
  换站后若仍停在目标报告，禁止再点侧栏。不要为选站打开网站表现、流量渠道、
  单词 overview_2、着陆页或 SERP 快照。dash「打开」只在无可用 sim 标签或确认耗尽时用一次。
  单词关键词报告（overview_2）继续先过 `about:blank`，避免“规模”组件沿用上一词。
- 额度文案、登录墙、验证码、跨主机跳转、空正文或无法识别的报告仍立即停止。镜像
  `widgetApi` 429 使用有界例外：先保存当前节点与脱敏 Network 证据，再切一个未尝试的可见 X1
  节点重查同一网站；每个节点最多一次且不循环。所有可见节点都返回 429 后才 checkpoint 停止。
- 页面交互使用元素就绪、精确结果出现和目标正文绑定等状态等待；不得为了规避识别而给每个
  点击添加随机抖动、伪造输入轨迹或轮换会话。35–55 秒只作为相邻完整报告之间的保守限速。
- 精确目标域名完整渲染、没有本次绑定 429 的站点级 `rendered_no_data` 是该站有效结果，应结束
  该站节点重试；它不证明节点的广泛能力恢复。只用全新高流量正控的真实访问量指标证明当前
  镜像报告能力；首页可见或目标小站无数据都不等于广泛能力已恢复。

# 已知陷阱

- 镜像与官方站的额度、登录态和会话状态彼此独立。官方站失败不代表镜像失败，镜像成功也不
  能证明官方站恢复。
- 首页标题仍可能显示“激活设置页面”；报告能力只能由带真实访问量的正控证明。
- 2026-08-17 直接在新后台标签页拼 `cnn.com` 路由时核心区为 no-data；用户通过快速搜索点击
  精确 `cnn.com` 后，同路由显示三个月总访问量 1.058B、月访问量 352.9M。CDP 只读复核与截图
  一致，证明前一次是未完成镜像选站状态，不是镜像无数据。
- 镜像的上游账号状态绑定具体标签页：工作页与新后台页的 `apc_user` 不同，新页重载时还会
  覆盖外部注入值。新建 target 不能替代已选站的工作标签页；使用现有或专用持久标签页前必须
  获得用户授权，并保持单标签串行。
- Quick Search 是 React 受控输入。用原生 `value` setter 清空后再 `Input.insertText` 会被旧状态
  回写，实测把 `cnn.com` 与 `recosoft.com` 拼成一个值。应先聚焦并 `select()` 全值，再通过
  CDP 输入替换；等待建议前必须回读输入值并要求与目标域名逐字相等。若输入已精确等于目标
  域名，则保留在途查询，不重新输入触发第二次慢查询；精确建议可延迟出现，默认选择等待上限
  为180秒，并与报告渲染等待分开。
- 新版建议行位于 `data-automation="quick-search-tab-all-websites"` 下，并以
  `data-automation-type="website"` 标识网站结果；`.querybar-item` 是页面顶部当前站点 chip，
  不是建议行。实测误用后即使下拉已出现 `recosoft.com`，脚本仍只看到旧 `cnn.com`。
- Search Overview 同页可能有有效 Organic 关键词表，同时在“付费登录页”等次级组件显示
  “未找到”空态。报告级关键词表、品牌拆分和点击/Organic-Paid 字段应优先于次级空态，不能
  把整页误判为 `no_data`。
- Quick Search 精确点击可能已经把 URL `key=` 改成新域名，但 SPA 正文和顶部站点 chip 仍停在
  上一个域名。此时不得接受旧正文，也不得把新站记为 `no_data`；目标 URL 持续成立而正文陈旧
  时只允许一次同标签 `Page.reload` 恢复，重载后仍不绑定则记录选站失败并停止实时查询。
- Quick Search 等待结束仍无精确 website 行时，`sim_3ue_ui.py`抛出
  `MirrorExactWebsiteNotFound`，并附带有界诊断：输入框回读、网站建议候选、候选类型计数、busy
  marker、当前 URL/标题和等待时长。调用方必须把诊断写入 partial/checkpoint 后停；该异常本身
  不能证明站点永久不在镜像索引，也不能直接算作站点级`no_data`或推进账本。2026-08-17 的
  `irental.ai`在旧55秒上限后仍延迟返回了精确网站行，证明“超时无候选”不能作为未收录终态。
- 2026-08-17/18 已落盘的 Website Performance / Search Overview 原文显示，网站分析左侧菜单含
  「网站表现」「流量来源渠道」「搜索」；进入搜索报告后页头是「搜索概况」。`sim_3ue_ui.py` 的
  `navigate_mirror_report_via_sidebar()` 只点击一次精确可见菜单，点击前要求当前 `key=` 已是
  目标域名，点击后要求 hash route、`key=` 与正文同时绑定。无法唯一确定目标或绑定失败时写
  typed diagnostic 并停止，不回退 hash 导航或模糊候选。
- 2026-08-18 在已绑定 `recipal.com` 的网站表现页只读复核：唯一可见「搜索」菜单的
  `href` **属性**是同页 hash（`#/digitalsuite/websiteanalysis/search-overview/...`），但
  `element.href` 属性值会被解析成 `https://pro.similarweb.com/#/...`。必须优先读
  `getAttribute('href')`，并把官方主机上的 websiteanalysis hash 模板视为同标签 SPA 路由，
  不能当成跨站离开。点击后仍要求最终 URL 留在 `sim.3ue.co`。
- 2026-09-04 连续采集 `app.alphametri.co` 再采根域 `alphametri.co`：Quick Search 可以把
  页面 `key=` 改成根域，但侧栏「搜索」的 href 仍是 `key=app.alphametri.co`。点击该 href 会把
  路由绑回子域。`current_key_is_bound` / `website_report_bind_status` 要求 key 与目标逐字相等；
  `navigate_mirror_report_via_sidebar` 在点击前若 href key 冲突则抛 `sidebar_href_stale_key`，
  不得把子域报告写成根域 `no_data` 或 `captured`。
- 2026-09-05：已登录的 `#/activation/home` 若没有 header `quick-search-bar`，`--attach-existing`
  会在选站时报 `mirror Quick Search control was not found`。该页不算可采集标签。关掉后读
  dash 配额；额度可用再「打开」，等到 Quick Search 出现。不要循环「打开」。覆盖循环见
  `growth-list-keyword-pipeline.md`。
- 2026-09-07：增长榜 294/299 次选站 `final_url` 落在网站表现，是采集器把「正文含网站表现」
  当成选站成功条件，并在 Search Overview 已绑定时仍 `Page.reload`。`livefontgenerator.com`
  证明 Quick Search 可以停在 search-overview 且侧栏零点击。选站成功改为任意已绑定网站报告
  （含 Website Keywords）；已绑定则禁止 Quick Search。网站表现不是目标页。
- 2026-09-10：`ottermind.ai` Quick Search → 网站表现 → Website Keywords 合计 Δused=170；用户着陆页约 10 分。已在词表页把 hash `key=` 改成 `yuzutime.io`：过程无网站表现/着陆页，31 行 complete，tooltip 485→515，Δused=**30**。换站同步 `pageFilter`（两点以上主机 `searchType=subdomain` / 点「子域名」，不要点「域」加载平台网络表），并带上 `IncludeNoneBranded=true` 与 Organic。芯片必须整行等于 host（`imychat.com` 不能用 `ai.imychat.com` 正文冒充）。芯片域名不够，要等到 `关键词 (N)` 或「似乎没有足够的数据」；`ambiguous_or_missing_full_table` / `no_new_rows_total_unverified` 不是 no_data。满 100 行停滚。网站表现 / 着陆页 / overview_2 / 无 key 的关键词研究首页不得记 captured。
- 页面出现“未找到”或空指标前，必须先检查本次操作之后的 CDP `Network.responseReceived`。只把
  host 精确为 `sim.3ue.co`、path 含 `/widgetApi/`、status 为 429 的响应归类为
  `mirror_widget_http_429`；保存时删除 query value、headers、cookies 和 body，仅保留 path、query
  key 名及有限状态字段。节点切换成功只表示配置已改变，不能作为恢复证据；同一站在新节点上
  渲染出绑定目标域名的报告才算恢复。
