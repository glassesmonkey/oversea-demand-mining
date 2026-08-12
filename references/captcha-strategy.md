# 网站被挡：分层降级策略

核心判断：**先问"这堵墙是哪种"，再问"要不要花钱"**。绝大多数被挡场景不该用 CapSolver 解决。

## 分层降级表

| 层 | 墙类型 | 识别特征 | 对策 | 工具 |
| --- | --- | --- | --- | --- |
| 0 | 有公开 API | — | 优先走 API，根本不开浏览器 | `freelancer.py` |
| 1 | 需登录但无验证码 | 302 到登录页 | 用真实 Chrome 的登录态（CDP 连 9222） | `cdp.py` |
| 2 | **Turnstile 小组件 / reCAPTCHA 表单墙** | 页面正常渲染，只有某个表单前有验证码块 | **CapSolver 自动解 + 注入** | `captcha.py --solve` |
| 3 | **Cloudflare 5s 盾 / Managed Challenge** | 整页拦截，"Just a moment…" / "Checking your browser" / `__cf_chl` / `cf-ray` | 真实登录态 profile 自然过；过不了 → 标 blocker + **换信源** | `cdp.py` + 换站 |
| 4 | **hCaptcha / AWS WAF / 人机墙** | "It needs a human touch"、hCaptcha widget、`awswafcaptcha` | **识别即放弃**，换信源，不硬刚 | `captcha.py`（只检测） |

## CapSolver 能解什么、不能解什么

**能解**（有 ProxyLess 任务类型）：

| 内部类型 | CapSolver task |
| --- | --- |
| `turnstile` | `AntiTurnstileTaskProxyLess` |
| `recaptcha_v2` | `ReCaptchaV2TaskProxyLess` |
| `recaptcha_v2_enterprise` | `ReCaptchaV2EnterpriseTaskProxyLess` |
| `recaptcha_v3` | `ReCaptchaV3TaskProxyLess` |
| `image_to_text` | `ImageToTextTask` |

**不能解**（`capsolver.UNSUPPORTED_CHALLENGE_TYPES`）：`hcaptcha`、`aws_waf`、`recaptcha_v3_enterprise`、`cloudflare_challenge`（5s 盾）。

⚠️ 最容易搞错的一点：**Cloudflare Turnstile ≠ Cloudflare 5s 盾**。
- Turnstile 是站长自己嵌在表单里的小组件 → 能解。
- 5s 盾/Managed Challenge 是 Cloudflare 在边缘整页拦截 → **花钱也解不了**，因为它校验的是 TLS 指纹、JS 环境、行为，不是一个可提交的 token。

检测器仍然会识别不能解的类型——目的是给出 **typed blocker**（明确的失败原因），而不是让你在那儿莫名其妙地重试。

## 三条防烧钱纪律

1. **「有 sitekey」≠「验证码在挡路」**
   页面上挂个隐形 reCAPTCHA v3 是常态。只有 `requires_intervention` 为真才该付费——判据是元素真实可见、或页面出现 "verify you are human" 文案、或提交按钮被 disable。
   `captcha.py` 会在 `reason: not_required` 时直接返回，不建任务。

2. **同一挑战不重复付费**
   `fact_cache.py` 按挑战指纹缓存结论（成功 5 分钟 / 失败 30 秒），落盘在 `~/.cache/oversea-demand-mining/`。指纹会剥离 URL 里的 hash 与 `session/token/nonce` 等易变参数，否则永远命中不了。

3. **per-host 付费上限**
   有些站每次提交都重出验证码，不设上限会无限烧钱。默认每 host 3 次（`captcha.DEFAULT_MAX_TASKS_PER_HOST`）。

## 关于 `applied` 的诚实说明

注入成功（`applied: true`）**只证明 token 写进了页面**，不证明目标站接受。
判据是四项证据之和 > 0：`fields_updated` / `callbacks_invoked` / `get_response_patched` / `client_response_fields_updated`。
真正的验收信号是后续提交是否成功——这一步在本 skill 范围外。

## 本轮实测教训

- **Upwork**：二轮（8/7）后台标签页还能正常抓，三轮（8/8）就被 Cloudflare 拦。**反爬会随时收紧，任何单一平台都不能当稳定信源**。
- **Fiverr**：搜索页和分类页都是人机墙。放弃，不绕过。
- 检测器有个真实坑：页面 HTML 里偶然出现 "hcaptcha" 字样会造出无 sitekey 的假信号。如果按「第一个 requires_intervention」选，假信号会压过真正可解的 Turnstile。`captcha._signal_rank` 已按「可解性 > 有 key > 可见」排序修掉。
