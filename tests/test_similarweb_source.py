#!/usr/bin/env python3

import os
import sys
import unittest
from unittest import mock


HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import human_pacing  # noqa: E402
import similarweb_source  # noqa: E402


class SimilarwebSourceTest(unittest.TestCase):
    def test_mirror_activation_url_normalizes_to_a_safe_origin(self):
        self.assertEqual(
            similarweb_source.normalize_base_url("https://sim.3ue.co/#/activation/home"),
            "https://sim.3ue.co",
        )
        self.assertEqual(
            similarweb_source.build_hash_url(
                "https://sim.3ue.co/#/activation/home",
                "digitalsuite/websiteanalysis/overview",
            ),
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview",
        )

    def test_untrusted_or_unsafe_sources_fail_closed(self):
        for value in (
            "http://sim.3ue.co",
            "https://example.com",
            "https://user:pass@sim.3ue.co",
            "https://sim.3ue.co:8443",
        ):
            with self.subTest(value=value):
                with self.assertRaises(similarweb_source.SimilarwebSourceError):
                    similarweb_source.normalize_base_url(value)

    def test_cli_precedes_environment_and_config(self):
        with mock.patch.dict(
            os.environ,
            {similarweb_source.ENV_NAME: "https://pro.similarweb.com"},
        ), mock.patch.object(
            similarweb_source.config,
            "get",
            return_value="https://pro.similarweb.com",
        ):
            self.assertEqual(
                similarweb_source.resolve_base_url("https://sim.3ue.co"),
                "https://sim.3ue.co",
            )

    def test_final_navigation_must_remain_on_the_selected_source(self):
        self.assertTrue(
            similarweb_source.url_matches_source(
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview",
                "https://sim.3ue.co",
            )
        )
        self.assertFalse(
            similarweb_source.url_matches_source(
                "https://pro.similarweb.com/#/digitalsuite/websiteanalysis/overview",
                "https://sim.3ue.co",
            )
        )

    def test_hash_route_query_params_reads_the_spa_key(self):
        self.assertEqual(
            similarweb_source.hash_route_query_params(
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
                "website-performance/*/999/3m?webSource=Total&key=cnn.com"
            ),
            {"webSource": ["Total"], "key": ["cnn.com"]},
        )

    def test_hash_route_path_ignores_the_embedded_query(self):
        self.assertEqual(
            similarweb_source.hash_route_path(
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
                "search-overview/*/999/3m?webSource=Total&key=recipal.com"
            ),
            "/digitalsuite/websiteanalysis/search-overview/*/999/3m",
        )


class HumanPacingTest(unittest.TestCase):
    def test_pause_uses_one_random_delay_and_one_sleep(self):
        slept = []
        delay = human_pacing.human_pause(
            35,
            55,
            random_fn=lambda low, high: (low + high) / 2,
            sleep_fn=slept.append,
        )
        self.assertEqual(delay, 45)
        self.assertEqual(slept, [45])

    def test_delay_range_rejects_more_than_one_minute(self):
        with self.assertRaises(ValueError):
            human_pacing.validate_delay_range(35, 61)


if __name__ == "__main__":
    unittest.main()
