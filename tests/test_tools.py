#!/usr/bin/env python3
"""Deterministic regressions for the demand-mining collectors.

These fixtures model live DOM/API shapes captured on 2026-08-11.  They do not
contain credentials, cookies, auth headers, or raw buyer identifiers.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import freelancer  # noqa: E402
import guru_pph  # noqa: E402
import sw_keywords  # noqa: E402
import sw_overview  # noqa: E402
import sw_referrals  # noqa: E402


class GuruRegression(unittest.TestCase):
    def test_job_detail_link_wins_over_category_and_location_links(self):
        rows = [{
            "txt": (
                "Posted 8 mins ago · 3 Quotes Received ||| "
                "Build recurring data pipeline ||| Fixed Price|$250 - $500| ||| "
                "Python ETL work ||| Data Engineering ||| Buyer A ||| "
                "United States ||| 10,301 Spent"
            ),
            "href": "/d/jobs/c/programming-development",
            "links": [
                "/d/jobs/c/programming-development",
                "/d/jobs/l/united-states",
                "/jobs/build-recurring-data-pipeline/1234567&SearchUrl=search.aspx?",
            ],
        }]
        got = guru_pph.parse_guru(rows)
        self.assertEqual(
            got[0]["href"],
            "https://www.guru.com/jobs/build-recurring-data-pipeline/1234567",
            "Guru output must contain the auditable job-detail URL, not a category/location URL",
        )

    def test_category_link_is_typed_invalid(self):
        got = guru_pph.parse_guru([{
            "txt": "Posted now ||| Example title ||| Fixed Price|$30-$50|",
            "href": "/d/jobs/c/programming-development",
        }])[0]
        self.assertIsNone(got["href"])
        self.assertEqual(got["url_status"], "invalid_job_detail_url")


class FreelancerBuyerRegression(unittest.TestCase):
    def test_private_buyer_salt_is_created_once_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "buyer-salt")
            first = freelancer.load_buyer_salt(path)
            second = freelancer.load_buyer_salt(path)
            self.assertEqual(first, second)
            self.assertEqual(len(first), 32)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_empty_buyer_salt_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "buyer-salt")
            open(path, "wb").close()
            with self.assertRaisesRegex(RuntimeError, "buyer salt file is empty"):
                freelancer.load_buyer_salt(path)

    def test_buyer_group_is_stable_pseudonymous_and_typed(self):
        fn = getattr(freelancer, "buyer_group_from_detail", None)
        self.assertIsNotNone(fn, "Freelancer collector needs an explicit buyer-grouping interface")
        detail = {"owner_id": 987654321}
        first = fn(detail, salt=b"deterministic-test-salt")
        second = fn(detail, salt=b"deterministic-test-salt")
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "available")
        self.assertEqual(first["source"], "owner_id")
        self.assertTrue(first["key"].startswith("flb_"))
        self.assertNotIn("987654321", json.dumps(first))

    def test_missing_buyer_identity_is_typed_not_counted(self):
        fn = getattr(freelancer, "buyer_group_from_detail", None)
        self.assertIsNotNone(fn, "Freelancer collector needs an explicit buyer-grouping interface")
        got = fn({}, salt=b"deterministic-test-salt")
        self.assertEqual(
            got,
            {"status": "buyer_identity_unavailable", "key": None, "source": None},
        )

    def test_detail_result_shape_and_new_id_priority(self):
        project = freelancer.project_from_detail_response({
            "result": {"owner_id_new": "fixture-new", "owner_id": 123}
        })
        got = freelancer.buyer_group_from_detail(
            project, salt=b"deterministic-test-salt"
        )
        self.assertEqual(got["status"], "available")
        self.assertEqual(got["source"], "owner_id_new")
        self.assertNotIn("fixture-new", json.dumps(got))
        self.assertNotIn("123", json.dumps(got))

    def test_old_wrong_nested_shape_cannot_create_false_group(self):
        project = freelancer.project_from_detail_response({
            "result": {"project": {"owner_id": 123}}
        })
        got = freelancer.buyer_group_from_detail(
            project, salt=b"deterministic-test-salt"
        )
        self.assertEqual(got["status"], "buyer_identity_unavailable")
        self.assertIsNone(got["key"])

    def test_raw_identity_fields_are_removed_before_output(self):
        clean = freelancer.sanitize_project({
            "id": 42,
            "title": "Fixture",
            "owner_id": 123,
            "owner_id_new": "new-id",
            "owner_info": {"id": 123},
        })
        self.assertEqual(clean, {"id": 42, "title": "Fixture"})
        encoded = json.dumps(clean)
        self.assertNotIn("owner_id", encoded)
        self.assertNotIn("new-id", encoded)


class KeywordGeneratorRegression(unittest.TestCase):
    class FakeTab:
        def goto(self, _url, wait=0):
            return None

        def wait_text(self, *_args, **_kwargs):
            return "Phrase match"

        def js(self, expr, timeout=60):
            if expr == "location.href":
                return (
                    "https://pro.similarweb.com/#/digitalsuite/acquisition/"
                    "findkeywords/keyword-generator-tool/999/28d?keyword=tech%20pack%20template"
                )
            if expr == sw_keywords.EXTRACT:
                return {
                    "keywordCells": [
                        "tech pack template",
                        "techpack template",
                        "tech pack template free download",
                    ],
                    "phraseCount": "43",
                    "totalTraffic": "14,730",
                }
            return None

    def test_column_container_is_normalized_to_unique_keyword_records(self):
        with mock.patch.object(sw_keywords.time, "sleep", return_value=None):
            got = sw_keywords.collect_seed(
                self.FakeTab(),
                "tech pack template",
                wait=1,
                scrolls=1,
                retry_on_empty=False,
            )
        self.assertEqual(
            [r[0] for r in got["rows"]],
            [
                "tech pack template",
                "techpack template",
                "tech pack template free download",
            ],
        )
        self.assertEqual(len(got["rows"]), 3)
        self.assertEqual(got["source_host"], "pro.similarweb.com")

    def test_mirror_route_is_built_from_the_same_keyword_contract(self):
        url = sw_keywords.build_url("tech pack template", "https://sim.3ue.co")
        self.assertTrue(url.startswith("https://sim.3ue.co/#/digitalsuite/"))
        self.assertIn("keyword=tech%20pack%20template", url)


class KeywordOverviewSourceRegression(unittest.TestCase):
    def test_mirror_route_is_built_from_the_same_keyword_contract(self):
        url = sw_overview.build_url("audio enhancer", "https://sim.3ue.co")
        self.assertTrue(url.startswith("https://sim.3ue.co/#/digitalsuite/"))
        self.assertIn("keyword=audio%20enhancer", url)


class ReferralsRegression(unittest.TestCase):
    def test_mirror_route_is_built_from_the_same_referral_contract(self):
        url = sw_referrals.build_url("lemonsqueezy.com", base_url="https://sim.3ue.co")
        self.assertTrue(url.startswith("https://sim.3ue.co/#/digitalsuite/"))
        self.assertIn("key=lemonsqueezy.com", url)

    def test_header_and_non_domains_never_enter_domain_rows(self):
        text = """Domains
(3)
Industry
Global Rank
Traffic Share
1
2
3
Referral
example.com
useful-tool.io
Programming and Developer Software
#123
#456
-
18.94%
6.01%
3.43%
"""
        got = sw_referrals.parse_referrals(text)
        domains = [row["domain"] for row in got["rows"]]
        self.assertEqual(domains, ["example.com", "useful-tool.io"])
        self.assertNotIn("Referral", domains)
        self.assertTrue(all(sw_referrals.DOMAIN_RE.fullmatch(d) for d in domains))
        self.assertEqual(
            [(row["rank"], row["share"]) for row in got["rows"]],
            [(2, "6.01%"), (3, "3.43%")],
            "Filtering the placeholder must not shift source ranks or traffic shares",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
