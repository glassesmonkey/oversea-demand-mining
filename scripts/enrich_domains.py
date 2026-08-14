#!/usr/bin/env python3
"""批量补齐域名的当前产品事实，为收银台入站榜建立可审计重筛台账。

这个脚本只采集当前页面证据，不判断值不值得做：
- 先清洗 TXT/TSV/CSV/JSON 输入并保留每个有效唯一域名；
- 用普通 HTTP 读取 title / description / H1 / canonical / CTA / pricing 链接；
- 元信息不足、JS 空壳或被拦截时标记 needs_browser/manual_review；
- 可选 --cdp-fallback，用用户已登录 Chrome 的自建后台标签页补证据；
- 输出覆盖率守恒，未知站不会被静默淘汰。

用法：
  python3 enrich_domains.py ~/Downloads/stripcheckoutjul.txt --out ./stripe-enriched.json
  python3 enrich_domains.py ./referrals.json --cdp-fallback --out ./enriched.json
"""
import argparse
import concurrent.futures
import csv
import ipaddress
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path


DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$",
    re.I,
)
HEADER_VALUES = {
    "domain", "domains", "website", "websites", "site", "sites",
    "域", "网站", "网址", "referral", "流量来源",
}
SOURCE_HEADER_MAP = {
    "行业": "industry",
    "industry": "industry",
    "全球排名": "global_rank",
    "global rank": "global_rank",
    "流量份额": "traffic_share",
    "traffic share": "traffic_share",
    "变动": "change",
    "change": "change",
}
BLOCK_MARKERS = (
    "attention required", "just a moment", "verify you are human",
    "checking your browser", "cloudflare ray id", "access denied",
    "人机验证",
)
GENERIC_TITLES = {"home", "homepage", "welcome", "untitled", "index"}
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0 Safari/537.36"
)
MAX_BODY_BYTES = 1_500_000


def normalize_domain(value):
    """把 URL/域名规范化为小写主机名；无法安全识别时返回 None。"""
    value = str(value or "").strip().strip("\ufeff").lower()
    if not value or value in HEADER_VALUES:
        return None
    if "://" not in value:
        candidate = value.split("/")[0].split("?")[0].split("#")[0]
    else:
        candidate = urllib.parse.urlsplit(value).hostname or ""
    candidate = candidate.strip(".[]")
    if candidate.startswith("www."):
        candidate = candidate[4:]
    try:
        candidate = candidate.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return candidate if DOMAIN_RE.fullmatch(candidate) else None


def _rows_from_json(data):
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("records"), list):
        return data["records"]
    if isinstance(data.get("rows"), list):
        return data["rows"]
    rows = []
    for item in data.get("slices") or []:
        if isinstance(item, dict):
            for row in item.get("rows") or []:
                if isinstance(row, dict):
                    merged = dict(row)
                    merged.setdefault("source_slice", item.get("category"))
                    rows.append(merged)
    return rows


def load_domains(path):
    """读取域名清单并返回 (records, ingest_summary)。每个有效域名只保留首条。"""
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    stripped = raw.lstrip()
    items = None
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            items = _rows_from_json(json.loads(raw))
        except json.JSONDecodeError:
            items = None

    if items is None:
        items = []
        active_headers = []
        for line_no, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            if "\t" in line:
                fields = next(csv.reader([line], delimiter="\t"))
            elif "," in line:
                fields = next(csv.reader([line]))
            else:
                fields = line.split()
            first = str(fields[0] if fields else "").strip().lower()
            if first in HEADER_VALUES:
                active_headers = [str(v).strip() for v in fields]
            source_fields = {}
            if active_headers and len(active_headers) == len(fields):
                for key, value in zip(active_headers[1:], fields[1:]):
                    normalized = SOURCE_HEADER_MAP.get(key.strip().lower(), key.strip())
                    source_fields[normalized] = value
            items.append({
                "domain": fields[0] if fields else "",
                "source_row": line_no,
                "source_columns": fields[1:],
                "source_fields": source_fields,
            })

    stats = Counter()
    stats["input_rows"] = len(items)
    seen = set()
    records = []
    for index, item in enumerate(items, 1):
        if isinstance(item, str):
            item = {"domain": item, "source_row": index}
        elif not isinstance(item, dict):
            stats["invalid_rows"] += 1
            continue
        raw_domain = item.get("domain") or item.get("website") or item.get("site") or ""
        if str(raw_domain).strip().strip("\ufeff").lower() in HEADER_VALUES:
            stats["header_rows"] += 1
            continue
        domain = normalize_domain(raw_domain)
        if not domain:
            stats["invalid_rows"] += 1
            continue
        if domain in seen:
            stats["duplicate_rows"] += 1
            continue
        seen.add(domain)
        source = {k: v for k, v in item.items() if k != "domain"}
        records.append({"domain": domain, "source": source})

    stats["valid_unique"] = len(records)
    return records, dict(stats)


class PageMetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts = []
        self.h1_parts = []
        self.description = ""
        self.og_description = ""
        self.canonical = ""
        self.pricing_url = ""
        self.ctas = []
        self.visible_parts = []
        self._title_depth = 0
        self._h1_depth = 0
        self._hidden_depth = 0
        self._interactive = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {str(k).lower(): str(v or "") for k, v in attrs}
        if tag in {"script", "style", "noscript", "svg"}:
            self._hidden_depth += 1
        if tag == "title":
            self._title_depth += 1
        if tag == "h1" and not self.h1_parts:
            self._h1_depth += 1
        if tag == "meta":
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            content = attrs.get("content", "").strip()
            if key == "description" and content:
                self.description = content
            elif key == "og:description" and content:
                self.og_description = content
        if tag == "link":
            rel = attrs.get("rel", "").lower().split()
            href = attrs.get("href", "").strip()
            if "canonical" in rel and href:
                self.canonical = href
        if tag in {"a", "button"}:
            self._interactive.append({
                "tag": tag,
                "href": attrs.get("href", ""),
                "parts": [],
            })

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if tag == "h1" and self._h1_depth:
            self._h1_depth -= 1
        if tag in {"script", "style", "noscript", "svg"} and self._hidden_depth:
            self._hidden_depth -= 1
        if tag in {"a", "button"} and self._interactive:
            current = self._interactive.pop()
            text = clean_text(" ".join(current["parts"]))
            if text and len(self.ctas) < 12:
                self.ctas.append(text[:160])
            href = current.get("href", "")
            haystack = (text + " " + href).lower()
            if not self.pricing_url and any(x in haystack for x in ("pricing", "price", "plans", "upgrade", "定价")):
                self.pricing_url = href

    def handle_data(self, data):
        text = clean_text(data)
        if not text:
            return
        if self._title_depth:
            self.title_parts.append(text)
        if self._h1_depth:
            self.h1_parts.append(text)
        if not self._hidden_depth and len(" ".join(self.visible_parts)) < 5000:
            self.visible_parts.append(text)
        for item in self._interactive:
            item["parts"].append(text)


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def parse_html(html, base_url=""):
    parser = PageMetadataParser()
    parser.feed(html)
    description = parser.description or parser.og_description
    pricing_url = parser.pricing_url
    if pricing_url and base_url:
        pricing_url = urllib.parse.urljoin(base_url, pricing_url)
    return {
        "title": clean_text(" ".join(parser.title_parts))[:500],
        "description": clean_text(description)[:1200],
        "h1": clean_text(" ".join(parser.h1_parts))[:500],
        "canonical": urllib.parse.urljoin(base_url, parser.canonical) if parser.canonical else "",
        "ctas": parser.ctas[:8],
        "pricing_url": pricing_url,
        "visible_text_length": len(clean_text(" ".join(parser.visible_parts))),
    }


def evidence_status(meta, raw_text=""):
    haystack = " ".join([
        meta.get("title", ""), meta.get("description", ""), meta.get("h1", ""),
        raw_text[:4000],
    ]).lower()
    if any(marker in haystack for marker in BLOCK_MARKERS):
        return "blocked"
    title = meta.get("title", "").strip()
    signals = sum(bool(meta.get(k)) for k in ("title", "description", "h1"))
    generic = title.lower() in GENERIC_TITLES or title.lower().strip() in {"", "www"}
    informative = len(" ".join([meta.get("description", ""), meta.get("h1", "")])) >= 50
    if signals >= 2 and informative and not generic:
        return "metadata_clear"
    return "needs_browser"


def _host_is_public(host):
    if not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    addresses = {item[4][0] for item in infos}
    if not addresses:
        return False
    for value in addresses:
        ip = ipaddress.ip_address(value)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            return False
    return True


def browser_url_is_public(url, host_checker=_host_is_public):
    """CDP 也拒绝被公开站重定向到 localhost/私网或非 HTTP(S) scheme。"""
    parsed = urllib.parse.urlsplit(str(url or ""))
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and host_checker(parsed.hostname)


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.parse.urlsplit(newurl).hostname
        if not _host_is_public(host):
            raise urllib.error.URLError("unsafe redirect target")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_url(url, timeout):
    host = urllib.parse.urlsplit(url).hostname
    if not _host_is_public(host):
        raise urllib.error.URLError("unsafe or unresolved host")
    opener = urllib.request.build_opener(SafeRedirectHandler())
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })
    with opener.open(req, timeout=timeout) as response:
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            return {
                "fetch_status": "non_html",
                "http_status": getattr(response, "status", None),
                "final_url": response.geturl(),
                "content_type": content_type,
                "evidence_status": "manual_review",
            }
        body = response.read(MAX_BODY_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
        html = body.decode(charset, errors="replace")
        final_url = response.geturl()
        meta = parse_html(html, final_url)
        return {
            "fetch_status": "ok",
            "http_status": getattr(response, "status", None),
            "final_url": final_url,
            "content_type": content_type,
            "evidence_status": evidence_status(meta, html),
            **meta,
        }


def fetch_domain(record, timeout=12):
    domain = record["domain"]
    checked_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    errors = []
    for scheme in ("https", "http"):
        url = f"{scheme}://{domain}/"
        try:
            result = _fetch_url(url, timeout=timeout)
            return {**record, **result, "fetch_source": "http", "checked_at": checked_at}
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            errors.append(f"{scheme}:{status}")
            if status in {401, 403, 429, 503}:
                return {
                    **record,
                    "fetch_status": "blocked",
                    "http_status": status,
                    "final_url": url,
                    "evidence_status": "needs_browser",
                    "fetch_source": "http",
                    "checked_at": checked_at,
                    "error": str(exc)[:300],
                }
        except Exception as exc:
            errors.append(f"{scheme}:{type(exc).__name__}")
    return {
        **record,
        "fetch_status": "unreachable",
        "evidence_status": "needs_browser",
        "fetch_source": "http",
        "checked_at": checked_at,
        "error": "; ".join(errors)[:300],
    }


BROWSER_EXTRACT = r"""(()=>{
 const q=(s)=>document.querySelector(s);
 const txt=(n)=>n?(n.innerText||n.textContent||'').trim():'';
 const links=[...document.querySelectorAll('a[href]')];
 const pricing=links.find(a=>/pricing|price|plans|upgrade|定价/i.test(txt(a)+' '+a.href));
 return {
  title:document.title||'',
  description:(q('meta[name="description"]')||q('meta[property="og:description"]'))?.content||'',
  h1:txt(q('h1')),
  canonical:q('link[rel~="canonical"]')?.href||'',
  ctas:[...document.querySelectorAll('button,a[href]')].map(txt).filter(Boolean).slice(0,8),
  pricing_url:pricing?.href||'',
  visible_text_length:txt(document.body).length,
  body_sample:txt(document.body).slice(0,4000)
 };
})()"""


def iter_browser_fallback(records):
    """用一个后台标签页逐条补采，并在每条完成后立即 yield，便于上层原子落盘。"""
    if not records:
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from cdp import Tab

    tab = None
    try:
        tab = Tab("about:blank", wait_after_create=1)
        tab.enable()
        for index, record in enumerate(records, 1):
            url = record.get("final_url") or f"https://{record['domain']}/"
            print(f"  browser {index}/{len(records)} {record['domain']}", file=sys.stderr)
            try:
                tab.goto("about:blank", wait=0.8)
                tab.goto(url, wait=3)
                current_url = tab.js("location.href", timeout=10)
                if not browser_url_is_public(current_url):
                    raise RuntimeError("unsafe or unresolved browser navigation target")
                meta = tab.js(BROWSER_EXTRACT, timeout=30)
                if not isinstance(meta, dict) or meta.get("__error__"):
                    raise RuntimeError(str(meta)[:300])
                body = meta.pop("body_sample", "")
                status = evidence_status(meta, body)
                record.update(meta)
                record["fetch_source"] = "cdp"
                record["evidence_status"] = (
                    "browser_confirmed" if status == "metadata_clear" else "manual_review"
                )
                record["browser_checked"] = True
            except Exception as exc:
                record["browser_checked"] = True
                record["evidence_status"] = "manual_review"
                record["browser_error"] = str(exc)[:300]
            yield record
    finally:
        if tab:
            tab.close()


def apply_browser_fallback(records, limit=0):
    pending = [r for r in records if r.get("evidence_status") != "metadata_clear"]
    if limit > 0:
        pending = pending[:limit]
    if not pending:
        return records
    for _record in iter_browser_fallback(pending):
        pass
    return records


def build_summary(records, ingest):
    statuses = Counter(r.get("evidence_status") or "unknown" for r in records)
    valid_unique = int(ingest.get("valid_unique", 0))
    summary = dict(ingest)
    summary.update({f"status_{k}": v for k, v in sorted(statuses.items())})
    summary["records_out"] = len(records)
    summary["silent_drop"] = valid_unique - len(records)
    summary["coverage_ok"] = summary["silent_drop"] == 0
    summary["unresolved"] = sum(
        v for k, v in statuses.items() if k in {"needs_browser", "manual_review", "blocked", "unknown"}
    )
    return summary


def main():
    ap = argparse.ArgumentParser(description="批量补齐域名 title/description/H1，并守恒输出覆盖率")
    ap.add_argument("input", help="TXT/TSV/CSV/JSON 域名清单或 sw_referrals.py 输出")
    ap.add_argument("--out", help="输出 JSON 路径；省略时打印到 stdout")
    ap.add_argument("--workers", type=int, default=6, help="HTTP 并发数（默认 6）")
    ap.add_argument("--timeout", type=int, default=12, help="单站 HTTP 超时秒数（默认 12）")
    ap.add_argument("--cdp-fallback", action="store_true", help="元信息不足时用后台 CDP 标签补采")
    ap.add_argument("--browser-limit", type=int, default=0, help="最多浏览器补采多少站；0=不设上限")
    ap.add_argument(
        "--signal-type",
        default="domain_list",
        help="输入信号类型；收银台榜建议填 hosted_checkout_referral_traffic",
    )
    args = ap.parse_args()

    seeds, ingest = load_domains(args.input)
    print(
        f"input={ingest.get('input_rows', 0)} valid_unique={ingest.get('valid_unique', 0)} "
        f"duplicates={ingest.get('duplicate_rows', 0)} headers={ingest.get('header_rows', 0)}",
        file=sys.stderr,
    )
    records = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(fetch_domain, row, args.timeout) for row in seeds]
        for index, future in enumerate(concurrent.futures.as_completed(futures), 1):
            records.append(future.result())
            if index % 25 == 0 or index == len(futures):
                print(f"  http {index}/{len(futures)}", file=sys.stderr)
    order = {row["domain"]: i for i, row in enumerate(seeds)}
    records.sort(key=lambda row: order[row["domain"]])

    if args.cdp_fallback:
        records = apply_browser_fallback(records, limit=args.browser_limit)

    summary = build_summary(records, ingest)
    payload = {
        "schema_version": 1,
        "source_file": str(Path(args.input).expanduser()),
        "signal_type": args.signal_type,
        "payment_completion": "unknown" if args.signal_type == "hosted_checkout_referral_traffic" else None,
        "merchant_revenue": "unknown" if args.signal_type == "hosted_checkout_referral_traffic" else None,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "summary": summary,
        "records": records,
    }
    if not summary["coverage_ok"]:
        raise RuntimeError(f"coverage mismatch: {summary}")
    encoded = json.dumps(payload, ensure_ascii=False, indent=1)
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(encoded + "\n", encoding="utf-8")
        print(f"saved -> {out}", file=sys.stderr)
    else:
        print(encoded)


if __name__ == "__main__":
    main()
