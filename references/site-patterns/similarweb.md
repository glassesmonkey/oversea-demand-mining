---
domain: pro.similarweb.com
aliases: [similarweb.com, sim.3ue.co]
updated: 2026-08-17
access: login-required
---

# 平台特征

关键词词量数据源。**必须复用真实 Chrome 的登录态**（CDP 9222），无法用裸 HTTP 请求。
官方站和已审计镜像共用 hash 路由；主机由 `--base-url`、
`OVERSEA_SIMILARWEB_BASE_URL` 或包外 `similarweb_base_url` 选择，并严格限制为 Skill 白名单。
镜像的独立登录态和风控见 `references/site-patterns/sim-3ue.md`。
四个采集面，分工不同：

| 页面 | 回答什么 | 脚本 |
| --- | --- | --- |
| Keyword Generator | 词族盘子：总量 + 构成 | `sw_keywords.py` |
| 关键词概览页 overview_2 | 单词能不能打：月量/SW-KD/CPC/SERP成分/头部占位者 | `sw_overview.py` |
| 网站搜索概况 search-overview | 该域搜索结构 + 热门非品牌摘要（站点贡献，不是市场规模） | `sw_search_overview.py` |
| Website Keywords website-keyword-v2 | 该域完整 SEO 词表（自然+非品牌；含规模、KD、点击、零点击）。找词默认只开这一张 | `website_keywords.py` |
| 网站分析 referrals | 谁在给某域名送流量（收银台反向玩法/竞品体检） | `sw_referrals.py` |

# 有效模式

## Keyword Generator（词族）

```
https://pro.similarweb.com/#/digitalsuite/acquisition/findkeywords/keyword-generator-tool/999/28d?searchEngine=google&keyword=<URL编码词>&webSource=Total&isWWW=*&tab=phraseMatch
```

- 词行：`document.querySelectorAll('.swTable-keywordCell')` 后直接读每个 cell 的文本。
  当前 DOM 是列式结构；向上找“含多行”的祖先会落到包含全部关键词的整列容器，
  造成几十个 cell 都返回同一列并被首词 key 覆盖成 1 行。
- 词族总量：页头文案 `语句匹配(N)` 与 `关键词总流量`（中文界面）/ `Phrase match (N)` `Total keyword traffic`

## 关键词概览页（单词指标）

```
https://pro.similarweb.com/#/digitalsuite/acquisition/keyword/organic/search/999/28d/overview_2?keyword=<URL编码词>
```

拿到：规模（月量）、点击量、零点击率、有机搜索难度（SW-KD）、付费流量竞争、
CPC 范围、总花费、SERP 成分、头部网站/网址。渲染标记文本用「规模」。
注意「规模」在页面出现两次（概况区 + 动态趋势区，数值不同）——必须锚定「概况」区块。

## 入站来源榜（referrals，收银台反向玩法）

```
https://pro.similarweb.com/#/digitalsuite/websiteanalysis/referrals/*/999/28d?webSource=Total&selectedTab=incomingTraffic&key=<域名>
```

对托管收银台域名 = 过去 28 天真实产生付款流量的站点名单（方法八的"支付出站"反向）：

- `checkout.stripe.com`：968 站（2026-08-08）——头部大厂 AI，长尾有 indie
- `lemonsqueezy.com`：264 站——几乎全 indie 工具，**信噪比最高，建议每月拉一次**
- `buy.paddle.com`：48 站——老牌桌面付费软件聚集地

内嵌收银台（Stripe Elements / Paddle inline）不产生出站记录：查不到 ≠ 不赚钱。
行业分片参数：`&referralsCategory=<Parent~Child>`（下划线格式，如
`Computers_Electronics_and_Technology~Programming_and_Developer_Software`）。

# 已知陷阱

- **裸 POST `/api/KeywordGenerator/google/suggest` 已被永久封锁**
  返回 429 且 `retry-after: 2147483647`（int32 最大值）= CloudFront 层永封该请求模式。
  账号和端点都没坏——UI 自己发的请求正常。别再试这条路。
- **🔴 SPA 哈希导航换词不刷新所有组件（静默数据污染，2026-08-08 实锤）**：
  在概览页连续换词批查，「规模」组件保留第一个词的值不刷新，而 KD/CPC 组件正常刷新
  ——17 个词全部返回同一个月量，且 KD 各不相同让数据看起来完全正常。
  **规避**：两次导航之间必须先导航 `about:blank` 强制整页重载（成本 2 秒）。
  判据：批查结果里任何指标出现"全部相同"，先怀疑此坑再怀疑数据。
- **表格 innerText 是列式渲染**：referrals 表和「关键词创意」相关词表的 innerText
  是先所有域名/词名、再逐列所有数值（行号块→名称块→行业块→排名块→份额块）。
  按行解析会静默错位。规避：优先 DOM 单元格选择器（`.swTable-keywordCell`）；
  只能用 innerText 时按列块对齐解析。
- referrals 的 `Referral` 是“无法归类来源”占位数据项，不是域名。解析时须先保留其位置
  完成 rank/share 对齐，再按 domain grammar 后过滤；提前删除会让后续份额左移。
- **路由猜错不报错**：hash 路由写错时不 404，只显示「输入查询以查看此报告」空状态页。
  规避：检测该文案即报错；路由失效时先开 overview 页从左侧导航 `a[href*=websiteanalysis]`
  提取当前真实路由。
- **UI 筛选交互脆弱**：referrals 页「新发现/Trending」chip 点击后表格进入空状态
  （2026-08-08 观测）。一切筛选走 URL 参数，不做 UI 点击。
- **虚拟列表/滚动**：Generator 表逐词行只抓到视口批次；referrals 表总数显示 N
  但只渲染前 ~100 行。规避：Generator 以「词族总量+构成抽验」为准；
  referrals 用 `referralsCategory` 行业分片抓长尾。
- **CDP Network 抓包会丢事件**：导航过程中 `responseReceived`/`loadingFinished`
  被消息循环吞掉。→ 改为读渲染后的 DOM。
- **偶发限流返回 0 条**：退避 15s 重试一次；再为 0 视为词族真实无量。
- **极小词无数据 ≠ 零量**：概览页对极小词「规模」为空（实测 `dog pedigree generator`），
  相关词表返回「没有结果」（实测 `place card maker`）。判读：保持未知，不推定为 0 或 <50/月，
  必须第二数据源（GKP/哥飞 KD 报告附带量）复核后才能引用。
- 免费/低配额账号对月访问几千以下的小站误差极大，只看量级和结构。
- 界面语言：所有解析标记按**中文界面**实测（规模/点击量/语句匹配…），英文界面
  匹配串是推断兜底、未实测。若用户切了界面语言导致解析空，先查这里。

# 数据判读

返回的「词族总流量」是语句匹配合计，**必须抽验构成**再引用——短词/多义词会被
无关搜索撑大。概览页月量与哥飞 KD 必须分开采信（KD 看盘面、SW 看体量），
互为第二来源。详见 `references/data-pitfalls.md`。

## 🔴 三个"量"不是一回事（拿错基数会差好几倍）

| 数字 | 在哪个页面 | 含义 | 实例（tech pack template） |
| --- | --- | --- | ---: |
| 「关键词总流量」 | Keyword Generator | **词族**语句匹配合计 | **14,340** |
| 「规模」 | 概览页 overview_2 | **单词**月搜索量 | **3,400** |
| 「点击量」 | 概览页 overview_2 | 扣零点击后**可分配点击** | **1,200** |
| 词行点击 | 网站搜索概况 | 该站窗口内从这个词拿到的点击 | 不是市场规模 |

2026-08-09 实测：前三者相差 12 倍。**收入估算的输入是「点击量」，不是「关键词总流量」**
——曾把词族总量当可捕获盘子，基数虚高 12 倍。词族总量只用于判"有没有盘子"。
增长榜找词的月流量门槛是「规模」，不是搜索概况词行点击，也不是 SEMrush 月搜；见 `screening-rules.md`。

同一批词的零点击率：`tech pack` **87%**、`tech pack template` **67%**。
高零点击是常态，**每次都要查**，别拿搜索量当流量。

换算方法与其余系数见 `references/revenue-estimation.md`。
