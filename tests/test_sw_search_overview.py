#!/usr/bin/env python3

import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

from sw_search_overview import (  # noqa: E402
    ORGANIC_KEYWORD_ROW_LIMIT,
    classify_rendered_overview,
    is_website_search_overview_url,
    merge_organic_keyword_rows,
    parse_organic_keywords,
    sim_page_targets,
)


def _organic_table_text(n: int) -> str:
    lines = ["热门非品牌关键词", "有机 vs 付费"]
    for i in range(n):
        lines.extend(
            [f"kw{i}", str(100 + i), "1.00%", "新", "100%", "0%"]
        )
    lines.append("探索竞争对手的策略")
    return "\n".join(lines)


class SearchOverviewParseTest(unittest.TestCase):
    def test_url_must_be_mirror_search_overview_not_keyword_page(self):
        host = "repurpose.io"
        good = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "999/28d?webSource=Total&key=repurpose.io"
        )
        keyword = (
            "https://sim.3ue.co/#/digitalsuite/acquisition/keyword/organic/"
            "search/999/28d/overview_2?keyword=foo"
        )
        official = (
            "https://pro.similarweb.com/#/digitalsuite/websiteanalysis/"
            "search-overview/999/28d?webSource=Total&key=repurpose.io"
        )
        stale = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "*/999/1m?webSource=Total&key=app.alphametri.co"
        )
        self.assertTrue(is_website_search_overview_url(good, host))
        self.assertFalse(is_website_search_overview_url(keyword, host))
        self.assertFalse(is_website_search_overview_url(official, host))
        self.assertFalse(is_website_search_overview_url(stale, "alphametri.co"))
        performance = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
            "website-performance/*/999/1m?webSource=Total&key=repurpose.io"
        )
        self.assertFalse(is_website_search_overview_url(performance, host))

    def test_parses_organic_rows_from_real_layout(self):
        with open(
            os.path.join(FIXTURES, "search_overview_sample.txt"),
            encoding="utf-8",
        ) as handle:
            text = handle.read()
        rows = parse_organic_keywords(text)
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual(rows[0]["keyword"], "ideogram")
        self.assertEqual(rows[0]["site_search_clicks_window"], 910)
        self.assertEqual(rows[1]["keyword"], "content repurposing")
        self.assertEqual(rows[1]["organic_share_percent"], 100.0)

    def test_parses_all_organic_rows_up_to_page_limit(self):
        rows = parse_organic_keywords(_organic_table_text(25))
        self.assertEqual(len(rows), 25)
        self.assertEqual(rows[0]["keyword"], "kw0")
        self.assertEqual(rows[24]["keyword"], "kw24")
        self.assertEqual(rows[24]["site_search_clicks_window"], 124)

        hundred = parse_organic_keywords(_organic_table_text(100))
        self.assertEqual(len(hundred), 100)
        self.assertEqual(hundred[-1]["keyword"], "kw99")

        capped = parse_organic_keywords(_organic_table_text(101))
        self.assertEqual(len(capped), ORGANIC_KEYWORD_ROW_LIMIT)
        self.assertEqual(capped[-1]["keyword"], "kw99")

    def test_merge_organic_keyword_rows_keeps_first_and_caps(self):
        first = parse_organic_keywords(_organic_table_text(3))
        extra = [
            {"keyword": "kw1", "site_search_clicks_window": 999},
            {"keyword": "kw3", "site_search_clicks_window": 103},
        ]
        merged = merge_organic_keyword_rows(first, extra, limit=4)
        self.assertEqual([row["keyword"] for row in merged], ["kw0", "kw1", "kw2", "kw3"])
        self.assertEqual(merged[1]["site_search_clicks_window"], 101)

    def test_captured_when_table_present(self):
        with open(
            os.path.join(FIXTURES, "search_overview_sample.txt"),
            encoding="utf-8",
        ) as handle:
            text = handle.read()
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "999/28d?webSource=Total&key=repurpose.io"
        )
        result = classify_rendered_overview(
            text, url, "repurpose.io", widget_429=False
        )
        self.assertEqual(result["kind"], "captured")
        self.assertFalse(result["empty_table"])

    def test_quota_is_stop_not_no_data(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "999/28d?webSource=Total&key=x.com"
        )
        result = classify_rendered_overview(
            "今日配额已经耗尽", url, "x.com", widget_429=False
        )
        self.assertEqual(result["kind"], "stop")
        self.assertEqual(result["stop_kind"], "quota_exhausted")

    def test_cross_host_is_stop_not_no_data(self):
        url = (
            "https://pro.similarweb.com/#/digitalsuite/websiteanalysis/"
            "search-overview/999/28d?webSource=Total&key=x.com"
        )
        result = classify_rendered_overview(
            "搜索概况\nx.com\n没有足够的数据", url, "x.com", widget_429=False
        )
        self.assertEqual(result["kind"], "stop")
        self.assertEqual(result["stop_kind"], "cross_host")

    def test_stale_subdomain_key_is_unbound_not_captured(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "*/999/1m?webSource=Total&key=app.alphametri.co"
            "&performanceOverTimeChartCurrency=USD"
        )
        text = "搜索概况\nalphametri.co\n热门非品牌关键词\n有机 vs 付费"
        result = classify_rendered_overview(
            text, url, "alphametri.co", widget_429=False
        )
        self.assertEqual(result["kind"], "stop")
        self.assertEqual(result["stop_kind"], "unbound_or_wrong_report")

    def test_typed_no_data_requires_bound_overview(self):
        with open(
            os.path.join(FIXTURES, "search_overview_nodata.txt"),
            encoding="utf-8",
        ) as handle:
            text = handle.read()
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "999/28d?webSource=Total&key=fotoshare.co"
        )
        result = classify_rendered_overview(
            text, url, "fotoshare.co", widget_429=False
        )
        self.assertEqual(result["kind"], "no_data")
        self.assertTrue(result["empty_table"])

    def test_loading_shell_is_unsettled_not_no_data(self):
        with open(
            os.path.join(FIXTURES, "search_overview_loading.txt"),
            encoding="utf-8",
        ) as handle:
            text = handle.read()
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "*/999/1m?webSource=Total&key=nexdrive.fit"
        )
        result = classify_rendered_overview(
            text, url, "nexdrive.fit", widget_429=False
        )
        self.assertEqual(result["kind"], "unsettled")

    def test_429_is_stop(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "999/28d?webSource=Total&key=a.com"
        )
        result = classify_rendered_overview(
            "搜索概况\na.com", url, "a.com", widget_429=True
        )
        self.assertEqual(result["stop_kind"], "upstream_rate_limited")

    def test_collect_skips_sidebar_when_already_on_search_overview(self):
        from unittest import mock
        import sw_search_overview as swo

        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "*/999/1m?webSource=Total&key=repurpose.io"
        )
        with open(
            os.path.join(FIXTURES, "search_overview_sample.txt"), encoding="utf-8"
        ) as fh:
            text = fh.read()
        tab = mock.Mock()
        tab.network_response_cursor.return_value = 0
        selection = {
            "status": "selected",
            "domain": "repurpose.io",
            "final_url": url,
            "selection_mode": "already_bound",
        }
        nav = {
            "status": "navigated",
            "report": "search_overview",
            "final_url": url,
            "clicked": False,
            "navigation_mode": "mirror_sidebar_click",
        }
        with mock.patch.object(swo, "require_mirror_tab"), mock.patch.object(
            swo, "select_exact_website", return_value=selection
        ), mock.patch.object(
            swo, "navigate_mirror_report_via_sidebar", return_value=nav
        ) as navigate, mock.patch.object(
            swo,
            "read_mirror_report_state",
            return_value={"url": url, "text": text, "title": "搜索概况"},
        ), mock.patch.object(
            swo, "mirror_widget_rate_limit_evidence", return_value=None
        ), mock.patch.object(
            swo, "require_matching_source"
        ), mock.patch.object(
            swo.time, "sleep"
        ):
            classified, _raw = swo.collect(
                tab, "repurpose.io", wait=5, base_url="https://sim.3ue.co"
            )
        navigate.assert_called_once()
        self.assertEqual(navigate.call_args.args[1], "search_overview")
        self.assertFalse(classified["navigation"]["clicked"])
        self.assertEqual(classified["kind"], "captured")
        self.assertIn("search-overview", classified["final_url"])
        self.assertNotIn("website-performance", classified["final_url"])

    def test_require_dashboard_quota_available_raises_on_exhaustion(self):
        from unittest import mock
        import sw_search_overview as swo

        tab = mock.Mock()
        tab.js.return_value = "Similarweb\nAPI 今日配额\n100%\n今日配额已经耗尽"
        with self.assertRaises(swo.MirrorUiError) as raised:
            swo.require_dashboard_quota_available(tab)
        self.assertIn("quota exhausted", str(raised.exception))

    def test_open_mirror_tab_skips_unresponsive_existing_then_creates(self):
        from unittest import mock
        import sw_search_overview as swo

        healthy = mock.Mock()
        hung = mock.Mock()
        hung.enable.side_effect = TimeoutError("Runtime.enable")
        created = mock.Mock()
        created.js.return_value = "https://sim.3ue.co/#/activation/home"

        def attach(target_id):
            if target_id == "hung":
                return hung
            if target_id == "ok":
                return healthy
            raise AssertionError(target_id)

        with mock.patch.object(swo, "list_sim_tabs", return_value=[{"id": "hung", "url": "https://sim.3ue.co/#/x"}, {"id": "ok", "url": "https://sim.3ue.co/#/y"}]), mock.patch.object(swo.Tab, "attach_existing", side_effect=attach):
            tab = swo.open_mirror_tab("https://sim.3ue.co", attach_existing=True)
        self.assertIs(tab, healthy)
        healthy.enable.assert_called()
        healthy.js.assert_called()
        hung.close.assert_called()

    def test_open_mirror_tab_skips_activation_home_without_quick_search(self):
        from unittest import mock
        import sw_search_overview as swo

        no_qs = mock.Mock()
        no_qs.js.side_effect = lambda expr, timeout=None: (
            "1" if str(expr) == "1" else False
        )
        with_qs = mock.Mock()
        with_qs.js.side_effect = lambda expr, timeout=None: (
            "1" if str(expr) == "1" else True
        )

        def attach(target_id):
            if target_id == "home":
                return no_qs
            if target_id == "ok":
                return with_qs
            raise AssertionError(target_id)

        with mock.patch.object(
            swo,
            "list_sim_tabs",
            return_value=[
                {
                    "id": "home",
                    "url": "https://sim.3ue.co/#/activation/home",
                },
                {
                    "id": "ok",
                    "url": "https://sim.3ue.co/#/digitalsuite/websiteanalysis",
                },
            ],
        ), mock.patch.object(swo.Tab, "attach_existing", side_effect=attach):
            tab = swo.open_mirror_tab("https://sim.3ue.co", attach_existing=True)
        self.assertIs(tab, with_qs)
        no_qs.close.assert_called()

    def test_sim_page_targets_only_keeps_mirror_pages(self):
        rows = sim_page_targets(
            [
                {"type": "page", "id": "1", "url": "https://sim.3ue.co/#/activation/home"},
                {"type": "page", "id": "2", "url": "https://pro.similarweb.com/#/x"},
                {"type": "background_page", "id": "3", "url": "https://sim.3ue.co/"},
            ]
        )
        self.assertEqual([row["id"] for row in rows], ["1"])

    def test_cli_help_starts_real_skill_entry(self):
        script = os.path.join(SCRIPTS, "sw_search_overview.py")
        completed = subprocess.run(
            [sys.executable, script, "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertIn("Search Overview", completed.stdout)
        self.assertIn("sim.3ue.co", completed.stdout)


if __name__ == "__main__":
    unittest.main()
