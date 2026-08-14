#!/usr/bin/env python3
"""域名重筛的离线回归：输入守恒、元信息分级、未知不静默淘汰。"""
import os
import sys
import tempfile
import unittest


HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import enrich_domains  # noqa: E402


class InputCoverageRegression(unittest.TestCase):
    def test_979_lines_with_repeated_headers_yield_968_unique_domains(self):
        lines = ["网站\t行业\t全球排名\t流量份额\t变动"]
        lines.extend([f"site{i}.example.com\t未知\t#1\t0.02%\t新" for i in range(968)])
        lines.extend(["网站\t行业\t全球排名\t流量份额\t变动"] * 9)
        lines.append("Referral\t未知\t-\t0.01%\t-")
        self.assertEqual(len(lines), 979)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as f:
            f.write("\n".join(lines))
            path = f.name
        try:
            records, stats = enrich_domains.load_domains(path)
        finally:
            os.unlink(path)
        self.assertEqual(len(records), 968)
        self.assertEqual(stats["input_rows"], 979)
        self.assertEqual(stats["valid_unique"], 968)
        self.assertEqual(stats["header_rows"], 11)
        self.assertEqual(records[0]["source"]["source_fields"]["industry"], "未知")
        self.assertEqual(records[0]["source"]["source_fields"]["traffic_share"], "0.02%")

    def test_duplicate_and_url_forms_normalize_without_silent_drop(self):
        content = "\n".join([
            "https://WWW.Example.com/pricing",
            "example.com",
            "useful-tool.io\tUnknown",
            "not a domain",
        ])
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as f:
            f.write(content)
            path = f.name
        try:
            records, stats = enrich_domains.load_domains(path)
        finally:
            os.unlink(path)
        self.assertEqual([r["domain"] for r in records], ["example.com", "useful-tool.io"])
        self.assertEqual(stats["duplicate_rows"], 1)
        self.assertEqual(stats["invalid_rows"], 1)
        summary = enrich_domains.build_summary([
            {**records[0], "evidence_status": "metadata_clear"},
            {**records[1], "evidence_status": "manual_review"},
        ], stats)
        self.assertTrue(summary["coverage_ok"])
        self.assertEqual(summary["silent_drop"], 0)
        self.assertEqual(summary["unresolved"], 1)


class MetadataRegression(unittest.TestCase):
    def test_browser_navigation_rejects_private_or_non_http_targets(self):
        checker = lambda host: host == "public.example"  # noqa: E731
        self.assertTrue(enrich_domains.browser_url_is_public("https://public.example/path", checker))
        self.assertFalse(enrich_domains.browser_url_is_public("http://127.0.0.1/admin", checker))
        self.assertFalse(enrich_domains.browser_url_is_public("file:///etc/passwd", checker))
        self.assertFalse(enrich_domains.browser_url_is_public("chrome-error://chromewebdata/", checker))

    def test_title_description_h1_and_pricing_are_extracted(self):
        html = """
        <html><head>
          <title>Color Confidence — Multi-photo color analysis</title>
          <meta name="description" content="Upload three photos and get a calibrated color-season report.">
          <link rel="canonical" href="/analysis">
        </head><body>
          <h1>Stop getting a different season from every selfie</h1>
          <a href="/pricing"><span>See pricing</span></a>
          <button>Upload photos</button>
        </body></html>
        """
        meta = enrich_domains.parse_html(html, "https://example.com/")
        self.assertIn("Multi-photo", meta["title"])
        self.assertIn("three photos", meta["description"])
        self.assertIn("different season", meta["h1"])
        self.assertEqual(meta["canonical"], "https://example.com/analysis")
        self.assertEqual(meta["pricing_url"], "https://example.com/pricing")
        self.assertIn("Upload photos", meta["ctas"])
        self.assertEqual(enrich_domains.evidence_status(meta, html), "metadata_clear")

    def test_generic_or_js_shell_metadata_needs_browser_not_rejection(self):
        html = "<html><head><title>Home</title></head><body><div id='root'></div></body></html>"
        meta = enrich_domains.parse_html(html, "https://unknown.example/")
        self.assertEqual(enrich_domains.evidence_status(meta, html), "needs_browser")

        js_shell = """
        <html><head><title>Showman</title></head>
        <body>We're sorry but this app doesn't work properly without JavaScript enabled.</body></html>
        """
        meta = enrich_domains.parse_html(js_shell, "https://showman.example/")
        self.assertEqual(enrich_domains.evidence_status(meta, js_shell), "needs_browser")

    def test_coverage_mismatch_is_visible(self):
        summary = enrich_domains.build_summary(
            [{"domain": "one.example", "evidence_status": "metadata_clear"}],
            {"input_rows": 2, "valid_unique": 2},
        )
        self.assertFalse(summary["coverage_ok"])
        self.assertEqual(summary["silent_drop"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
