---
name: oversea-demand-mining
description: 海外需求挖掘的数据采集与收入量级估算工具箱，含实战避坑指南。提供 Similarweb 词量/词族采集、单词概览指标（月量/SW-KD/CPC/零点击/SERP成分）、收银台入站名单（checkout.stripe.com/lemonsqueezy/paddle，谁在收款）与竞品入站体检、哥飞 KD 批量查询、Freelancer/Guru/PeoplePerHour 付费任务抓取、AdSense 收入量级换算（哥飞口径 UV×PV/UV×展示/PV×ECPM）、CDP 后台标签页助手，以及被反爬拦截时的分层降级策略（含 CapSolver 解 Turnstile/reCAPTCHA）。当需要抓关键词词量/难度、估算某个词或站点能带来多少广告收入、判断流量值不值这个开发量、查谁在真实收款、采集外包平台付费任务、用 CDP 复用浏览器登录态取数，或遇到 Cloudflare/人机墙拦截时使用。只做数据与换算，不含评分表、立项门槛与 go/no-go 裁决——那些属于方法论文档。
metadata:
  requires:
    python: ">=3.11"
    pip: ["websocket-client"]
---

# oversea-demand-mining

**做什么**：把海外需求挖掘中会反复踩的坑固化成可直接跑的脚本 + 速查文档。
覆盖两件事——「数据怎么干净地拿到、被挡了怎么办」，以及「拿到的数怎么换算成收入量级」。

**不做什么**：打分表、立项门槛、漏斗设计、go/no-go 裁决。
收入估算只出**区间与量级**，"$20/月做不做"由你决定；判断标准属于方法论文档，不在本 skill。

**边界自查**：如果输出开始变成「你的站应该怎么改」，就已经越界了——
本 skill 的本职是给系数和数据，不是做站点优化。

## 前置检查

```bash
DEMAND_SKILL_DIR="${CODEX_HOME:-$HOME/.codex}/skills/oversea-demand-mining"
python3 "$DEMAND_SKILL_DIR/scripts/check_deps.py"
```

首次使用需要配置（密钥存在 skill 包外）：

```bash
mkdir -p ~/.config/oversea-demand-mining
cp "$DEMAND_SKILL_DIR/config.example.toml" ~/.config/oversea-demand-mining/config.toml
# 编辑填入 web_cafe_kd_token（KD 查询用）；capsolver_api_key 可留空
```

## 工具选择

| 我要什么 | 用哪个 | 需要 CDP? |
| --- | --- | --- |
| 关键词**月量/词族构成** | `sw_keywords.py` | ✅ 需登录态 Similarweb |
| 单词**月量/SW-KD/CPC/SERP成分/头部占位者** | `sw_overview.py` | ✅ 需登录态 Similarweb |
| **谁在收款**（收银台入站名单）/ 竞品入站体检 | `sw_referrals.py` | ✅ 需登录态 Similarweb |
| 关键词**难度 + 前十盘面** | `kd.py` | ❌ |
| 外包平台**付费任务**（主力信源） | `freelancer.py` | ❌ 公开 API |
| 买家**历史花费**证据 | `guru_pph.py --guru-pages` | ✅ |
| 英国向任务（旁证） | `guru_pph.py --pph-paths` | ✅ |
| 页面**验证码检测** | `captcha.py --url` | ✅ |
| 解 Turnstile/reCAPTCHA | `captcha.py --url --solve` | ✅ + capsolver key |
| **点击量 → 月收入量级** | `revenue_model.py` | ❌ |
| **自有 ECPM/展示PV 基准** | `calibrate_adsense.py` | ❌ 吃 AdSense CSV |
| 方法三**信源饱和证据账本**完整性 | `validate_evidence.py` | ❌；仅离线校验 |
| 自己写采集脚本 | `cdp.py`（作为库 import） | ✅ |

## 命令清单

```bash
DEMAND_SKILL_DIR="${CODEX_HOME:-$HOME/.codex}/skills/oversea-demand-mining"; cd "$DEMAND_SKILL_DIR/scripts"

python3 check_deps.py                                     # 环境/配置/CDP 自检
python3 freelancer.py --list-skills | grep -i excel       # 找技能标签 id
python3 freelancer.py --skill 55 --skill 36 --limit 200 --out ./raw   # 拉活跃付费任务
python3 freelancer.py --skill 55 --limit 20 --enrich-buyers --out ./raw # 入围项匿名 buyer 分组
python3 kd.py "csv merger" "combine csv files"            # 批量查 KD
python3 kd.py --file words.txt --out ./kd                 # 批量查并存 markdown 报告
python3 sw_keywords.py "tech pack template" --sample 10   # 查词族总量 + 构成抽验
python3 sw_keywords.py --file seeds.txt --out ./sw        # 批量词族
python3 sw_overview.py "funeral program maker" --out ./ov # 单词月量/SW-KD/CPC/SERP成分
python3 sw_referrals.py lemonsqueezy.com --out ./ref      # 收银台入站名单（谁在收款）
python3 guru_pph.py --guru-pages 13 --out ./raw           # Guru 全量（含买家花费）
python3 guru_pph.py --pph-paths "" "?page=2" --out ./raw  # PeoplePerHour
python3 captcha.py --url https://site.com/login           # 只检测，不花钱
python3 captcha.py --url https://site.com/login --solve   # 检测→解→注入（花钱）
python3 capsolver.py --selftest                           # 验 capsolver 配置与端点
python3 fact_cache.py --stats                             # 看防重复付费缓存
python3 validate_evidence.py ./ledger.json                # 方法三 scoped-saturation 账本；0/1/2 结构化退出

# 收入量级估算（哥飞口径：UV→PV→展示→收入）
python3 calibrate_adsense.py ~/Downloads/report.csv        # 自有 ECPM/展示PV 系数（喂给 revenue_model）
python3 calibrate_adsense.py ~/Downloads/report.csv --upside   # 额外算存量对照（机会成本用）
python3 revenue_model.py --clicks 4700 --rank 2-3 --ecpm 3-5 --pv-per-uv 2 --imp-per-pv 2-3
python3 revenue_model.py --daily-uv 60000 --ecpm 2.5 --pv-per-uv 2.36 --imp-per-pv 2  # 体检已知站
python3 sw_overview.py "kw" | python3 revenue_model.py --rank 2-3 --ecpm 3-5 --imp-per-pv 2
```

数据走 stdout、进度走 stderr，所以 `python3 freelancer.py --skill 55 > data.json` 拿到的是纯净 JSON。

`validate_evidence.py` 只校验冻结六工作流的 `scoped_saturation` 证据完整性，并明确拒绝
`budget_candidate`。它不能替代方法论文的 go/no-go，也不验证 URL 内容、跨平台实体同一性或
SaaS 关键词月量；候选仍需单独通过预算门和搜索需求门。

## 已知坑速查

**Similarweb**（详见 `references/site-patterns/similarweb.md`）
- 裸 POST suggest 接口**已被 CloudFront 永久封锁**，别再试；改导航 UI 页读 DOM
- CDP Network 抓包在导航场景会丢事件 → 读渲染后 DOM 更稳
- 虚拟滚动只能抓到部分行 → 以「词族总量 + 构成抽验」判断，别强求逐词月量
- 🔴 **哈希导航换词不刷新所有组件**（批查月量全变成第一个词的值，且无报错）→ 词间必须 about:blank 强制重载；批查结果任何一列全同值先怀疑此坑
- 表格 innerText 是**列式渲染**（先全部名称再逐列数值），行式解析静默错位 → 用 DOM 单元格选择器或按列块对齐
- 路由猜错不报错，只显示「输入查询以查看此报告」空态页 → 检测该文案即报错；UI 筛选 chip 也别点（会进空态），筛选走 URL 参数
- 极小词无数据 ≠ 零量 → 按 <50/月处理，第二来源复核后才能引用

**CDP 连接**（详见 `references/env-pitfalls.md` 第 5.5 节）
- chrome-devtools / playwright MCP 连的是**自己拉起的实例，无用户 cookie**，取登录态只认 9222 直连（cdp.py）
- 建 tab 只走 `Target.createTarget {background:true}`；HTTP `/json/new` 会前台激活（抢焦点）

**数据判读**（详见 `references/data-pitfalls.md`）
- **词族污染**：短词/多义词总量会被无关搜索撑大（`tech pack` 显示 1.011M，实为 backpack/modpack）。引用前必看构成
- **同买家重发**：同任务多贴 + 预算递减 + 时间连续 = 钓低价，按买家去重而非贴数
- **buyer identity 为 null 时不能去重**：必须输出 `buyer_identity_unavailable`；既不能合并为同一买家，也不能计作不同买家
- **KD ≠ 量**：哥飞对长尾常取不到量，「无量 ≠ 零量」；反过来「低 KD + 零量」是标准死相
- Freelancer 的 `query` 参数不可用，必须 `jobs[]` 过滤；技能列表是 dict 不是 list

**收入估算**（哥飞口径，详见 `references/revenue-estimation.md`）
- 公式：`月收入 = 月UV × PV/UV × 展示/PV × ECPM / 1000`。基数锚点：日UV1000 × ECPM$1 × 1 × 1 = **月 $30**
- 🔴 **三个"量"不是一回事**：Generator「关键词总流量」14,340 ≠ 概览页「规模」3,400 ≠ 「点击量」1,200。**只吃「点击量」**，拿错基数差 12 倍
- 🔴 **必须拆 ECPM 和 展示/PV，别用 Page RPM**：`RPM = ECPM × 展示/PV`，前者靠地理/品类（难改），后者靠页面广告位（今天就能改）。混成一个数会误判归因
- **广告位密度是最便宜的杠杆**：本机实测各站提到 2.5 展示/PV，零新增流量 **+$43/月（+23%）**
- **Similarweb「访问量」≠ UV**：间隔 >30 分钟即计新访问。搜索型一次性工具取"每人每天 1 次"，误取 3 次会差 3 倍
- **零点击每次都要查**：实测 67–87%
- **禁止双重折算**：零点击率只扣一次；「新站份额」与「排名 CTR」是同一件事，不可叠乘（曾因此门槛虚高 3–7 倍）
- **排名必须指定**：第 9 位与第 3 位 CTR 差 20–40 倍，"能进前十"不构成收入依据
- **两个 KD 源打架取高的**（实测哥飞 31.4 vs SW-KD 56），只引有利的那个是自欺
- **付费钩子词要单独验量**：曾假设"generator 作付费入口"，实测仅 430/月
- **必须对照现有资产**：新站 vs 改广告位 / 提排名，后者常快一个数量级

**环境**（详见 `references/env-pitfalls.md`）
- macOS 没有 `timeout` → 后台任务 + `pgrep` 轮询
- Python 缓冲会让后台任务看着像死了 → `python3 -u` + 写日志文件
- urllib 默认 UA 会被某些服务 403

**被挡**（详见 `references/captcha-strategy.md`）
- **Turnstile 小组件 ≠ Cloudflare 5s 盾**：前者 CapSolver 能解，后者花钱也解不了
- hCaptcha / AWS WAF / 人机墙：识别即放弃，换信源，不硬刚
- 「页面有 sitekey」≠「验证码在挡路」——`requires_intervention` 才是付费依据
- 反爬会随时收紧（Upwork 8/7 可用、8/8 被挡），任何单一平台都不能当稳定信源

## 环境卫生

- 只在自建后台标签页操作（`background: true`，不抢焦点），**不碰用户已有 tab**，任务结束关掉
- 连的是用户真实登录态的 Chrome，操作要克制：不外联、不发帖、不改站点状态
- 遇人机墙/验证码即停，**不绕过 bot 检测**；能解的只有本 skill 明确列出的类型
- 密钥只从包外 `~/.config/oversea-demand-mining/config.toml` 读，**绝不打印到输出或日志**

## References

| 文件 | 何时加载 |
| --- | --- |
| `references/data-pitfalls.md` | 拿到词量/任务数据后，判断结论前 |
| `references/revenue-estimation.md` | **任何"这个值不值得做"的问题之前**；口径、换算链、系数来源 |
| `tests/test_revenue.py` | 改过公式或系数后跑一次（17 项，含哥飞算例回归） |
| `references/env-pitfalls.md` | 脚本跑不动、后台任务无输出、macOS 命令缺失时 |
| `references/captcha-strategy.md` | 任何被拦截场景；决定要不要花钱解之前 |
| `references/site-patterns/<domain>.md` | 采集某个具体站点前，先看它的入口与陷阱 |

## 站点经验自积累

每次踩到新站的坑，追加到 `references/site-patterns/<domain>.md`（照 `_template.md`）。
纪律：**只写经过验证的事实，不写未确认的猜测**；反爬状态会变，记下观测日期。
现有：`freelancer` `guru` `peopleperhour` `similarweb` `upwork`(blocked) `fiverr`(blocked)
