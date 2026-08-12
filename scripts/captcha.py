#!/usr/bin/env python3
"""验证码检测 + token 注入（移植自 easybacklink captcha_continuation.js 的浏览器内 JS）。

配 cdp.py 使用：检测跑在页面里（Runtime.evaluate），与宿主语言无关，所以 JS 原样移植。

⚠️ 诚实边界（照抄 easybacklink 的设计）：
- 检出 hCaptcha / AWS WAF / Cloudflare 5s 盾 → 返回 typed blocker，**不建 CapSolver 任务**。
  这些花钱也解不了，应换信源。见 references/captcha-strategy.md。
- 「页面上有 sitekey」≠「验证码正在挡路」。requires_intervention 才是该不该付费的依据
  （元素真实可见 / 页面有 "verify you are human" 文案 / 提交按钮被 disable）。
  少了这一层判断会对着隐形 reCAPTCHA v3 白烧钱。
- solved_applied 只证明 token 注入成功，**不证明目标站接受**。所以有 per-host 付费上限。

用法：
  python3 captcha.py --url https://example.com/login          # 只检测，不花钱
  python3 captcha.py --url https://example.com/login --solve  # 检测→解→注入（需 capsolver key）
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp import Tab
import capsolver as _capsolver
from fact_cache import FactCache

# 每个 host 默认最多付费解几次——防「每次提交都重新出验证码」的站点无限烧钱
DEFAULT_MAX_TASKS_PER_HOST = 3

# ---- 页面内检测器（原样移植 observeCaptchaChallenge 的 evaluate 体） ----
DETECT_JS = r"""(async () => {
  const values = []; const idx = new Map();
  const rendered = (n) => {
    if (!n || !n.isConnected) return false;
    const s = getComputedStyle(n);
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity || 1) > 0;
  };
  const add = (type, key, invisible, facts) => {
    facts = facts || {};
    const k = type + ':' + (key || '');
    const next = { type, website_key: key || '', is_invisible: !!invisible,
                   is_visible: !!facts.is_visible, requires_intervention: false, ...facts };
    if (!idx.has(k)) { idx.set(k, values.length); values.push(next); return; }
    const i = idx.get(k);
    values[i] = { ...values[i], ...next, is_visible: values[i].is_visible || next.is_visible };
  };
  const keyFromUrl = (v) => {
    try { const u = new URL(v, location.href);
      return u.searchParams.get('k') || u.searchParams.get('sitekey') || u.searchParams.get('render') || '';
    } catch { return ''; }
  };
  const scripts = [...document.querySelectorAll('script')];
  const srcs = scripts.map(s => String(s.src || '')).join(' ');
  const inline = scripts.map(s => String(s.textContent || '')).join('\n');

  // 解不了的类型也要检出——为了给出 typed blocker 而不是莫名失败
  if (/awswafcaptcha|aws-waf-token/i.test(srcs + ' ' + inline)) add('aws_waf', '');
  if (/hcaptcha\.com|h-captcha/i.test(srcs + ' ' + document.documentElement.innerHTML)) {
    const n = document.querySelector('.h-captcha, [data-hcaptcha-widget-id]');
    add('hcaptcha', String((n && n.getAttribute('data-sitekey')) || ''));
  }
  // Cloudflare 5s 盾 / Managed Challenge：整页拦截，CapSolver 无解
  if (/__cf_chl|cf_chl|cf-ray/i.test(document.documentElement.innerHTML) ||
      /checking your browser|just a moment|verifying you are human/i.test(document.body ? document.body.innerText : '')) {
    add('cloudflare_challenge', '', false, { is_visible: true });
  }

  const enterprise = /recaptcha\/enterprise/i.test(srcs) ||
                     (window.grecaptcha && typeof window.grecaptcha.enterprise === 'object');
  const roots = [document];
  for (let i = 0; i < roots.length && roots.length < 64; i++) {
    for (const n of roots[i].querySelectorAll('*')) if (n.shadowRoot) roots.push(n.shadowRoot);
  }
  for (const root of roots) {
    for (const el of root.querySelectorAll(
      '.g-recaptcha, .cf-turnstile, [data-sitekey], iframe[src*="recaptcha"], iframe[src*="challenges.cloudflare.com"]')) {
      const src = String(el.getAttribute('src') || '');
      const key = String(el.getAttribute('data-sitekey') || keyFromUrl(src));
      const turnstile = el.classList.contains('cf-turnstile') ||
                        /challenges\.cloudflare\.com/i.test(src) || key.startsWith('0x');
      const hcap = el.classList.contains('h-captcha') || /hcaptcha\.com/i.test(src);
      const vis = rendered(el) && el.getAttribute('data-size') !== 'invisible';
      add(turnstile ? 'turnstile' : hcap ? 'hcaptcha'
            : enterprise ? 'recaptcha_v2_enterprise' : 'recaptcha_v2',
          key, el.getAttribute('data-size') === 'invisible',
          turnstile ? { is_visible: vis, action: String(el.getAttribute('data-action') || ''),
                        cdata: String(el.getAttribute('data-cdata') || '') }
                    : { is_visible: vis });
    }
    for (const s of root.querySelectorAll('script[src]')) {
      const src = String(s.getAttribute('src') || '');
      const key = keyFromUrl(src);
      if (/challenges\.cloudflare\.com/i.test(src)) add('turnstile', key);
      if (/recaptcha/i.test(src) && key && key !== 'explicit') {
        const am = /(?:pageAction|action)\s*[:=]\s*['"]([^'"]+)/i.exec(inline);
        if (/[?&]render=/i.test(src)) {
          add(enterprise ? 'recaptcha_v3_enterprise' : 'recaptcha_v3', key, true,
              { page_action: (am && am[1]) || 'submit' });
        } else {
          add(enterprise ? 'recaptcha_v2_enterprise' : 'recaptcha_v2', key, /size=invisible/i.test(src));
        }
      }
    }
    for (const c of root.querySelectorAll('[class*="captcha" i], [id*="captcha" i]')) {
      const img = c.querySelector('img[src^="data:image/"], canvas');
      const ans = c.querySelector('input:not([type="hidden"]):not([type="submit"]), textarea');
      if (!img || !ans) continue;
      let body = '';
      if (img.tagName === 'IMG') body = String(img.getAttribute('src') || '').replace(/^data:image\/[^;]+;base64,/i, '');
      else { try { body = img.toDataURL('image/png').replace(/^data:image\/[^;]+;base64,/i, ''); } catch {} }
      if (body) add('image_to_text', '', false, { image_body: body, is_visible: rendered(c) });
    }
  }
  // ★ 是否「真的挡路」——决定该不该付费的关键判断
  const visibleText = [...document.querySelectorAll(
    'main, form, dialog, [role="dialog"], [role="alert"], [aria-live], [class*="captcha" i], [id*="captcha" i]')]
    .filter(rendered).some(n => /\b(?:captcha|human verification|prove you are human|verify (?:that )?you are human|security challenge)\b/i
      .test(String(n.innerText || n.textContent || '')));
  const blockedSubmit = [...document.querySelectorAll('button[type="submit"], input[type="submit"], button:not([type])')]
    .some(n => {
      if (!rendered(n) || n.disabled !== true) return false;
      const ctx = [n.innerText, n.value, n.getAttribute('aria-label'), n.getAttribute('title'),
                   n.closest('form, [role="dialog"]') && n.closest('form, [role="dialog"]').innerText]
                  .filter(Boolean).join(' ');
      return /\b(?:captcha|human verification|prove you are human|security challenge)\b/i.test(ctx);
    });
  for (const v of values) v.requires_intervention = !!(v.is_visible || visibleText || blockedSubmit);
  return { url: location.href, captcha_signals: values };
})()"""

# ---- token 注入（移植 applyCaptchaTokenInDocument） ----
INJECT_JS = r"""((cfg) => {
  const { value, create_missing_fields, response_names, callback_selector,
          patch_recaptcha_clients, patch_turnstile_api } = cfg;
  const audit = { fields_updated: 0, callbacks_invoked: 0 };
  const resolveCb = (name) => { if (!name) return null;
    try { return String(name).split('.').reduce((t, p) => t && t[p], window); } catch { return null; } };

  for (const name of response_names) {
    let f = document.querySelector('textarea[name="' + name + '"], input[name="' + name + '"]');
    if (!f) { if (!create_missing_fields) continue;
      f = document.createElement('textarea'); f.name = name; f.style.display = 'none';
      document.body.appendChild(f); }
    f.value = value;
    f.dispatchEvent(new Event('input', { bubbles: true }));
    f.dispatchEvent(new Event('change', { bubbles: true }));
    audit.fields_updated += 1;
  }
  for (const el of (callback_selector ? document.querySelectorAll(callback_selector) : [])) {
    const cb = resolveCb(el.getAttribute('data-callback'));
    if (typeof cb === 'function') { try { cb(value); audit.callbacks_invoked += 1; } catch {} }
  }
  const clients = patch_recaptcha_clients
    ? ((window.___grecaptcha_cfg && window.___grecaptcha_cfg.clients) || {}) : {};
  const collect = (v, seen) => { seen = seen || new Set();
    if (!v || typeof v !== 'object' || seen.has(v)) return []; seen.add(v);
    const out = []; let items = [];
    try { items = Object.values(v); } catch { return out; }
    for (const it of items) { if (it && typeof it === 'object') {
      let cb = null; try { cb = it.callback; } catch {}
      if (typeof cb === 'function') out.push(cb);
      out.push(...collect(it, seen)); } }
    return out; };
  if (patch_recaptcha_clients) for (const cb of collect(clients)) {
    try { cb(value); audit.callbacks_invoked += 1; } catch {} }

  const seed = (root, token, seen) => { seen = seen || new Set();
    if (!root || (typeof root !== 'object' && typeof root !== 'function') || seen.has(root)) return 0;
    seen.add(root); let updated = 0; let keys = [];
    try { keys = Object.keys(root); } catch { return 0; }
    for (const k of keys) { let cur = null;
      try { cur = root[k]; } catch { continue; }
      const nk = String(k || '').toLowerCase().replace(/[^a-z0-9]/g, '');
      const slot = nk === 'response' || nk === 'token' || nk.endsWith('response') ||
                   nk.endsWith('token') || nk.includes('recaptcharesponse');
      if (slot && (typeof cur === 'string' || cur == null)) {
        try { root[k] = token; updated += 1; } catch {} continue; }
      updated += seed(cur, token, seen); }
    return updated; };
  const cru = patch_recaptcha_clients ? seed(clients, value) : 0;
  if (cru > 0) audit.client_response_fields_updated = cru;

  let patched = 0;
  const patchObj = (o) => {
    if (!o || (typeof o !== 'object' && typeof o !== 'function')) return;
    let orig = null; try { orig = o.getResponse; } catch { return; }
    if (typeof orig !== 'function') return;
    try { o.__odmCaptchaToken = value;
      if (orig.__odmPatched) { patched += 1; return; }
      const bound = orig.bind(o);
      const p = function (...a) { let r = ''; try { r = bound(...a); } catch { r = ''; }
        return r || o.__odmCaptchaToken || value; };
      p.__odmPatched = true; o.getResponse = p; patched += 1;
    } catch {} };
  try { if (patch_recaptcha_clients) { patchObj(window.grecaptcha);
      patchObj(window.grecaptcha && window.grecaptcha.enterprise); }
    if (patch_turnstile_api) patchObj(window.turnstile); } catch {}
  if (patched > 0) audit.get_response_patched = patched;
  return audit;
})"""


def injection_plan(challenge_type):
    if challenge_type == "turnstile":
        return {"response_names": ["cf-turnstile-response"],
                "callback_selector": '.cf-turnstile[data-callback], [data-sitekey^="0x"][data-callback]',
                "patch_recaptcha_clients": False, "patch_turnstile_api": True}
    return {"response_names": ["g-recaptcha-response"],
            "callback_selector": '.g-recaptcha[data-callback], [data-sitekey]:not(.cf-turnstile)[data-callback]',
            "patch_recaptcha_clients": True, "patch_turnstile_api": False}


def observe(tab):
    """检测当前页面的验证码信号。返回 {url, captcha_signals:[...]}"""
    d = tab.js(DETECT_JS, timeout=45)
    if not isinstance(d, dict) or "__error__" in (d or {}):
        return {"url": tab.js("location.href"), "captcha_signals": [], "error": str(d)[:200]}
    return d


def _signal_rank(s):
    """信号排序：越小越优先。

    坑（实测）：页面 HTML 里偶然出现 'hcaptcha' 字样会造出一个无 sitekey 的假信号；
    JS 原版「取第一个 requires_intervention」会让这种假信号压过真正可解的 Turnstile，
    导致明明能解却被判成 unsupported。所以这里按「可解性 > 有 key > 可见」排序。
    """
    t = str(s.get("type", "")).lower()
    supported = t in _capsolver.ENABLED_CHALLENGE_TYPES
    has_key = bool(s.get("website_key")) or bool(s.get("image_body"))
    return (
        0 if s.get("requires_intervention") else 1,
        0 if supported else 1,
        0 if has_key else 1,
        0 if s.get("is_visible") else 1,
    )


def build_challenge(digest):
    """挑出该处理的那个信号。对应 JS buildChallenge，但排序更严（见 _signal_rank）。"""
    signals = digest.get("captcha_signals") or []
    if not signals:
        return None
    sig = sorted(signals, key=_signal_rank)[0]
    t = str(sig.get("type", "")).strip().lower()
    ch = {"type": t, "websiteURL": digest.get("url"),
          "websiteKey": sig.get("website_key") or "",
          "isInvisible": bool(sig.get("is_invisible")),
          "pageAction": sig.get("page_action"), "action": sig.get("action"),
          "cdata": sig.get("cdata"), "body": sig.get("image_body"),
          "requires_intervention": bool(sig.get("requires_intervention")), "raw": sig}
    ch["enabled"] = t in _capsolver.ENABLED_CHALLENGE_TYPES
    return ch


def apply_token(tab, token, challenge_type="recaptcha_v2"):
    """注入 token，返回 audit。任一计数 > 0 即视为注入成功。"""
    cfg = {"value": token, "create_missing_fields": True, **injection_plan(challenge_type)}
    expr = f"({INJECT_JS})({json.dumps(cfg)})"
    audit = tab.js(expr, timeout=45)
    return audit if isinstance(audit, dict) else {}


def injection_evidence(audit):
    return sum(int(audit.get(k, 0) or 0) for k in
               ("fields_updated", "callbacks_invoked",
                "get_response_patched", "client_response_fields_updated"))


def solve_and_apply(tab, digest=None, max_tasks_per_host=DEFAULT_MAX_TASKS_PER_HOST,
                    cache=None):
    """检测→（必要时）付费解→注入。返回 typed receipt（不含 token）。"""
    digest = digest or observe(tab)
    ch = build_challenge(digest)
    if not ch:
        return {"attempted": False, "solved": False, "reason": "no_captcha_detected"}
    # 「有 sitekey」≠「在挡路」：不挡路就别花钱
    if not ch.get("requires_intervention"):
        return {"attempted": False, "solved": False, "challenge_type": ch["type"],
                "reason": "not_required",
                "hint": "检出 sitekey 但未阻挡（多为隐形 v3）；不付费。"}
    if ch["type"] in _capsolver.UNSUPPORTED_CHALLENGE_TYPES:
        return {"attempted": False, "solved": False, "challenge_type": ch["type"],
                "reason": "captcha_type_not_enabled",
                "hint": "CapSolver 无此类型 ProxyLess 任务（5s盾/hCaptcha/AWS WAF）；"
                        "换信源或用真实登录态 profile，勿硬刚。"}

    cache = cache or FactCache()
    seen = cache.inspect(ch)
    if not seen["should_create_provider_task"]:
        return {"attempted": False, "solved": False, "challenge_type": ch["type"],
                "reason": "provider_fact_reused", "retry_after_ms": seen["retry_after_ms"],
                "provider_fact": seen["provider_fact"],
                "hint": "同一挑战近期已处理过，复用结论避免重复付费。"}

    receipt = _capsolver.solve_challenge(ch)
    if not receipt.get("solved"):
        cache.remember(ch, "failure", dict(receipt))
        return dict(receipt)

    token = receipt.solution()
    if receipt.get("solution_kind") != "token":
        cache.remember(ch, "success", dict(receipt))
        out = dict(receipt)
        out["hint"] = "图片验证码明文已解出，请用返回的 solution_ref 手动填入输入框。"
        return out

    audit = apply_token(tab, token, ch["type"])
    applied = injection_evidence(audit) > 0
    out = dict(receipt)
    out.update({"applied": applied, "injection": audit})
    if not applied:
        out["reason"] = "captcha_injection_unconfirmed"
    out["note"] = "applied 只证明 token 注入成功，不证明目标站接受。"
    cache.remember(ch, "success" if applied else "failure", out)
    return out


def main():
    ap = argparse.ArgumentParser(description="验证码检测 / 解决（配 CDP 真实浏览器）")
    ap.add_argument("--url", required=True, help="要检测的页面 URL")
    ap.add_argument("--solve", action="store_true", help="检测到后调用 CapSolver 解并注入（花钱）")
    ap.add_argument("--wait", type=int, default=8, help="导航后等待秒数")
    args = ap.parse_args()

    tab = Tab()
    try:
        tab.enable()
        tab.goto(args.url, wait=args.wait)
        digest = observe(tab)
        sigs = digest.get("captcha_signals", [])
        print(f"URL: {digest.get('url')}")
        print(f"检出信号 {len(sigs)} 个:")
        for s in sigs:
            # 不打印 image_body（可能很大）
            brief = {k: v for k, v in s.items() if k != "image_body"}
            print("  " + json.dumps(brief, ensure_ascii=False))
        if not args.solve:
            ch = build_challenge(digest)
            if ch and ch["type"] in _capsolver.UNSUPPORTED_CHALLENGE_TYPES:
                print(f"\n⚠️ {ch['type']} — CapSolver 解不了，换信源。见 references/captcha-strategy.md")
            return 0
        res = solve_and_apply(tab, digest)
        print("\n结果: " + json.dumps(res, ensure_ascii=False))
    finally:
        tab.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
