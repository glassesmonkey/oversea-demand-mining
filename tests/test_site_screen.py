#!/usr/bin/env python3
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import site_screen  # noqa: E402


class SiteScreenTest(unittest.TestCase):
    def test_generic_ai_stays_pending(self):
        result = site_screen.classify("snapgen.ai", "Free unlimited AI video generator")
        self.assertEqual(result["status"], "pending")
        self.assertIsNone(result["rule"])

    def test_downloader_excluded(self):
        result = site_screen.classify(
            "downreels.com", "Instagram Reels Downloader & Saver — Free HD"
        )
        self.assertEqual(result, {"status": "exclude", "rule": "downloader_tos"})
        self.assertIn("downloader_tos", site_screen.ALLOWED_EXCLUDE_RULES)

    def test_suno_downloader_excluded(self):
        result = site_screen.classify(
            "sunoaidownload.com", "Suno Downloader - Free, No Sign-up Suno AI Music Downloader"
        )
        self.assertEqual(result["rule"], "downloader_tos")

    def test_youtube_transcript_is_not_downloader(self):
        result = site_screen.classify(
            "youtubetotranscript.org", "YouTube to Transcript | Free Video Transcription Tool"
        )
        self.assertEqual(result["status"], "pending")

    def test_instagram_alias_without_full_brand_is_downloader(self):
        self.assertTrue(site_screen.is_downloader_tos("", "insta reel download"))
        self.assertTrue(site_screen.is_downloader_tos("", "reels download"))
        self.assertFalse(site_screen.is_downloader_tos("", "how to download pgn file form chess.com"))

    def test_login_subdomain_skipped_when_root_queued(self):
        queued = {"alphametri.co", "app.alphametri.co"}
        result = site_screen.classify(
            "app.alphametri.co",
            "Log in · alphametri.co",
            queued_hosts=queued,
        )
        self.assertEqual(result["rule"], "login_subdomain_skip")

    def test_login_subdomain_kept_when_root_not_queued(self):
        result = site_screen.classify(
            "app.dfirst.ai",
            "Full-Stack AI Marketing Agent | DFIRST AI",
            queued_hosts={"app.dfirst.ai"},
        )
        self.assertEqual(result["status"], "pending")

    def test_login_title_on_app_subdomain_is_skipped(self):
        result = site_screen.classify(
            "app.telusinternational.ai",
            "Login - AI Platform",
            queued_hosts={"app.telusinternational.ai"},
        )
        self.assertEqual(result["rule"], "login_subdomain_skip")

    def test_unrelated_subdomain_not_treated_as_login(self):
        result = site_screen.classify(
            "traits.zqbapp.cn",
            "Traits Application",
            queued_hosts={"zqbapp.cn", "traits.zqbapp.cn"},
        )
        self.assertEqual(result["status"], "pending")

    def test_iptv_and_google_still_excluded(self):
        self.assertEqual(
            site_screen.classify("realm-iptv.us", "Best IPTV Subscription")["rule"],
            "iptv_piracy",
        )
        self.assertEqual(
            site_screen.classify("notebook.google.com", "Sign in - Google Accounts")["rule"],
            "big_brand",
        )

    def test_apply_ledger_flips_pending_downloader(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unique = [
                {
                    "host": "downreels.com",
                    "title": "Instagram Reels Downloader & Saver — Free HD",
                },
                {"host": "snapgen.ai", "title": "Free unlimited AI video generator"},
            ]
            ledger = [
                {"host": "downreels.com", "status": "captured", "rule": None, "title": unique[0]["title"]},
                {"host": "snapgen.ai", "status": "pending", "rule": None, "title": unique[1]["title"]},
            ]
            unique_path = root / "unique.jsonl"
            ledger_path = root / "ledger.jsonl"
            unique_path.write_text(
                "".join(json.dumps(row) + "\n" for row in unique), encoding="utf-8"
            )
            ledger_path.write_text(
                "".join(json.dumps(row) + "\n" for row in ledger), encoding="utf-8"
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = site_screen.main(
                    ["--apply-ledger", str(ledger_path), "--unique", str(unique_path)]
                )
            self.assertEqual(code, 0)
            updated = [
                json.loads(line)
                for line in ledger_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            by_host = {row["host"]: row for row in updated}
            self.assertEqual(by_host["downreels.com"]["status"], "exclude")
            self.assertEqual(by_host["downreels.com"]["rule"], "downloader_tos")
            self.assertEqual(by_host["snapgen.ai"]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
