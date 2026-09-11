#!/usr/bin/env python3

import json
import os
import sys
import unittest
from unittest import mock


HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

from similarweb_source import hash_route_query_params  # noqa: E402
from sim_3ue_ui import (  # noqa: E402
    MIRROR_SIDEBAR_REPORTS,
    HOME_SEARCH_CONTAINER,
    QUICK_SEARCH_BAR,
    MirrorExactWebsiteNotFound,
    MirrorSidebarNavigationError,
    MirrorUpstreamRateLimited,
    MirrorUiError,
    _js_string,
    _quick_search_input_js,
    choose_sidebar_candidate,
    click_sidebar_candidate,
    click_dashboard_similarweb_open,
    click_exact_website_row,
    list_visible_sidebar_candidates,
    open_header_quick_search,
    quick_search_bar_present,
    ensure_dashboard_similarweb_node,
    exact_website_row_count,
    mirror_widget_rate_limit_evidence,
    navigate_mirror_report_via_sidebar,
    next_available_node_number,
    node_number,
    parse_dashboard_quota,
    preferred_node_label,
    preserve_or_replace_quick_search_value,
    QUICK_SEARCH_PLACEHOLDER,
    quick_search_diagnostic,
    reload_exact_route_if_body_stale,
    replace_quick_search_value,
    report_url_is_target,
    select_exact_website,
    selected_website_report_ready,
    current_key_is_bound,
    sidebar_href_conflicts_with_domain,
    sidebar_href_key,
    website_report_bind_status,
    apply_location_hash,
    bind_website_keywords_host,
    forbidden_findword_capture_url,
    is_website_keywords_route,
    rewrite_website_keywords_hash_key,
    website_keywords_capture_url,
    website_keywords_hash_for_host,
    website_keywords_search_type,
)


class FakeQuickSearchTab:
    def __init__(self, before, observed):
        self.before = before
        self.observed = observed
        self.sent = []

    def js(self, expression, timeout=20):
        if "selectionStart" in expression:
            return {"value": self.before, "start": 0, "end": len(self.before)}
        return self.observed

    def send(self, method, params, timeout=20):
        self.sent.append((method, params))
        return {}


class FakeExactWebsiteTab:
    def __init__(self, result):
        self.result = result
        self.expressions = []

    def js(self, expression, timeout=20):
        self.expressions.append(expression)
        return self.result


class FakeQuickSearchDiagnosticTab:
    def __init__(self, result):
        self.result = result
        self.expressions = []

    def js(self, expression, timeout=20):
        self.expressions.append(expression)
        return self.result


class FakeSelectionTab:
    def js(self, expression, timeout=20):
        if "let input" in expression or "getClientRects" in expression:
            return True
        return None


class FakeStaleReportTab:
    def __init__(self):
        self.sent = []

    def send(self, method, params, timeout=20):
        self.sent.append((method, params, timeout))
        return {}


class FakeNetworkTab:
    def __init__(self, rows):
        self.rows = rows

    def network_responses_since(self, cursor, **filters):
        self.cursor = cursor
        self.filters = filters
        return self.rows


class FakeDashboardNodeTab:
    def __init__(self):
        self.sent = []

    def send(self, method, params, timeout=20):
        self.sent.append((method, params, timeout))
        return {}


class DashboardQuotaTest(unittest.TestCase):
    def test_quick_search_replaces_a_selected_controlled_value(self):
        tab = FakeQuickSearchTab("cnn.com", "recosoft.com")
        observed = replace_quick_search_value(tab, "recosoft.com")
        self.assertEqual(observed, "recosoft.com")
        self.assertEqual(
            tab.sent,
            [("Input.insertText", {"text": "recosoft.com"})],
        )

    def test_quick_search_rejects_appended_controlled_value_before_selection_wait(self):
        tab = FakeQuickSearchTab("cnn.com", "cnn.comrecosoft.com")
        with self.assertRaisesRegex(MirrorUiError, "value mismatch"):
            replace_quick_search_value(tab, "recosoft.com")

    def test_identical_slow_query_is_not_retyped_and_restarted(self):
        tab = FakeQuickSearchTab("unused", "irental.ai")
        with mock.patch(
            "sim_3ue_ui.replace_quick_search_value"
        ) as replace:
            observed = preserve_or_replace_quick_search_value(
                tab,
                "irental.ai",
            )
        self.assertEqual(observed, "irental.ai")
        replace.assert_not_called()

    def test_quick_search_bar_present_requires_header_control(self):
        tab = mock.Mock()
        tab.js.return_value = True
        self.assertTrue(quick_search_bar_present(tab))
        self.assertIn(QUICK_SEARCH_BAR, tab.js.call_args.args[0])
        self.assertNotIn(HOME_SEARCH_CONTAINER, tab.js.call_args.args[0])

        tab.js.return_value = False
        self.assertFalse(quick_search_bar_present(tab))

        tab.js.side_effect = TimeoutError("Runtime.evaluate")
        self.assertFalse(quick_search_bar_present(tab))

    def test_header_quick_search_is_opened_when_website_section_is_absent(self):
        tab = mock.Mock()
        tab.js.side_effect = [False, True]
        self.assertTrue(open_header_quick_search(tab))
        self.assertEqual(tab.js.call_count, 2)
        self.assertIn(QUICK_SEARCH_BAR, tab.js.call_args_list[1].args[0])

    def test_header_quick_search_does_not_click_when_website_section_exists(self):
        tab = mock.Mock()
        tab.js.return_value = True
        self.assertTrue(open_header_quick_search(tab))
        self.assertEqual(tab.js.call_count, 1)
        self.assertNotIn(QUICK_SEARCH_BAR, tab.js.call_args.args[0])

    def test_quick_search_input_js_skips_activation_home_box(self):
        snippet = _quick_search_input_js(_js_string(QUICK_SEARCH_PLACEHOLDER))
        self.assertIn(HOME_SEARCH_CONTAINER, snippet)
        self.assertIn("closest", snippet)

    def test_different_query_is_replaced(self):
        tab = FakeQuickSearchTab("unused", "cnn.com")
        with mock.patch(
            "sim_3ue_ui.replace_quick_search_value",
            return_value="irental.ai",
        ) as replace:
            observed = preserve_or_replace_quick_search_value(
                tab,
                "irental.ai",
            )
        self.assertEqual(observed, "irental.ai")
        replace.assert_called_once_with(tab, "irental.ai")

    def test_exact_website_count_uses_suggestion_panel_not_current_site_chip(self):
        tab = FakeExactWebsiteTab(1)
        self.assertEqual(exact_website_row_count(tab, "recosoft.com"), 1)
        expression = tab.expressions[0]
        self.assertIn("quick-search-tab-all-websites", expression)
        self.assertIn("data-automation-type=\"website\"", expression)
        self.assertNotIn("querybar-item", expression)

    def test_exact_website_click_requires_the_suggestion_panel_contract(self):
        tab = FakeExactWebsiteTab(True)
        self.assertTrue(click_exact_website_row(tab, "recosoft.com"))
        self.assertIn("quick-search-tab-all-websites", tab.expressions[0])

    def test_quick_search_diagnostic_preserves_bounded_identity_evidence(self):
        tab = FakeQuickSearchDiagnosticTab(
            {
                "current_url": "https://sim.3ue.co/#/activation/home",
                "document_title": "Web Intelligence",
                "observed_input_value": "irental.ai",
                "input_visible": True,
                "website_section_count": 1,
                "website_candidates": [
                    {"text": "irentals.com", "href": "https://sim.3ue.co/#/other"}
                ],
                "website_candidates_total": 1,
                "website_candidates_truncated": False,
                "result_type_counts": {"website": 1, "keyword": 3},
                "busy_marker_count": 0,
            }
        )
        observed = quick_search_diagnostic(
            tab,
            "irental.ai",
            "exact_website_row_absent_after_timeout",
            45,
        )
        self.assertEqual(observed["observed_input_value"], "irental.ai")
        self.assertEqual(observed["website_candidate_count"], 1)
        self.assertEqual(observed["exact_website_candidate_count"], 0)
        self.assertEqual(observed["result_type_counts"]["keyword"], 3)
        self.assertIn("quick-search-tab-all-websites", tab.expressions[0])

    def test_stale_identical_query_is_retyped_once_after_grace(self):
        diagnostic = {
            "status": "captured",
            "phase": "exact_website_row_absent_after_timeout",
            "observed_input_value": "funneloftheweek.com",
            "exact_website_candidate_count": 0,
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.website_suggestion_section_present",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.read_quick_search_value",
            return_value="funneloftheweek.com",
        ), mock.patch(
            "sim_3ue_ui.preserve_or_replace_quick_search_value",
            return_value="funneloftheweek.com",
        ), mock.patch(
            "sim_3ue_ui.replace_quick_search_value",
            return_value="funneloftheweek.com",
        ) as replace, mock.patch(
            "sim_3ue_ui.exact_website_row_count",
            return_value=0,
        ), mock.patch(
            "sim_3ue_ui.quick_search_diagnostic",
            return_value=diagnostic,
        ), mock.patch("sim_3ue_ui.time.sleep"), mock.patch(
            "sim_3ue_ui.STALE_IDENTICAL_QUERY_RESTART_SECONDS",
            0,
        ):
            with self.assertRaises(MirrorExactWebsiteNotFound):
                select_exact_website(
                    FakeSelectionTab(),
                    "funneloftheweek.com",
                    timeout=0.001,
                )
        replace.assert_called_once()

    def test_freshly_typed_query_is_not_retyped_during_selection_wait(self):
        diagnostic = {
            "status": "captured",
            "phase": "exact_website_row_absent_after_timeout",
            "observed_input_value": "funneloftheweek.com",
            "exact_website_candidate_count": 0,
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.website_suggestion_section_present",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.read_quick_search_value",
            return_value="lightfield.app",
        ), mock.patch(
            "sim_3ue_ui.preserve_or_replace_quick_search_value",
            return_value="funneloftheweek.com",
        ), mock.patch(
            "sim_3ue_ui.replace_quick_search_value",
            return_value="funneloftheweek.com",
        ) as replace, mock.patch(
            "sim_3ue_ui.exact_website_row_count",
            return_value=0,
        ), mock.patch(
            "sim_3ue_ui.quick_search_diagnostic",
            return_value=diagnostic,
        ), mock.patch("sim_3ue_ui.time.sleep"), mock.patch(
            "sim_3ue_ui.STALE_IDENTICAL_QUERY_RESTART_SECONDS",
            0,
        ):
            with self.assertRaises(MirrorExactWebsiteNotFound):
                select_exact_website(
                    FakeSelectionTab(),
                    "funneloftheweek.com",
                    timeout=0.001,
                )
        replace.assert_not_called()

    def test_wrong_previous_site_suggestions_retype_fresh_query_once(self):
        diagnostic = {
            "status": "captured",
            "phase": "exact_website_row_absent_after_timeout",
            "observed_input_value": "neatvideo.com",
            "exact_website_candidate_count": 0,
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.website_suggestion_section_present",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.read_quick_search_value",
            return_value="storezar.com",
        ), mock.patch(
            "sim_3ue_ui.preserve_or_replace_quick_search_value",
            return_value="neatvideo.com",
        ), mock.patch(
            "sim_3ue_ui.replace_quick_search_value",
            return_value="neatvideo.com",
        ) as replace, mock.patch(
            "sim_3ue_ui.exact_website_row_count",
            return_value=0,
        ), mock.patch(
            "sim_3ue_ui.stale_wrong_website_suggestions",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.quick_search_diagnostic",
            return_value=diagnostic,
        ), mock.patch("sim_3ue_ui.time.sleep"), mock.patch(
            "sim_3ue_ui.STALE_IDENTICAL_QUERY_RESTART_SECONDS",
            0,
        ):
            with self.assertRaises(MirrorExactWebsiteNotFound):
                select_exact_website(
                    FakeSelectionTab(),
                    "neatvideo.com",
                    timeout=0.001,
                )
        replace.assert_called_once()

    def test_exact_website_absence_raises_typed_error_with_diagnostic(self):
        diagnostic = {
            "status": "captured",
            "phase": "exact_website_row_absent_after_timeout",
            "observed_input_value": "irental.ai",
            "exact_website_candidate_count": 0,
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.website_suggestion_section_present",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.replace_quick_search_value",
            return_value="irental.ai",
        ), mock.patch(
            "sim_3ue_ui.exact_website_row_count",
            return_value=0,
        ), mock.patch(
            "sim_3ue_ui.quick_search_diagnostic",
            return_value=diagnostic,
        ), mock.patch("sim_3ue_ui.time.sleep"):
            with self.assertRaises(MirrorExactWebsiteNotFound) as raised:
                select_exact_website(FakeSelectionTab(), "irental.ai", timeout=0.001)
        self.assertEqual(raised.exception.diagnostic, diagnostic)

    def test_widget_429_evidence_drops_query_values_headers_and_body(self):
        tab = FakeNetworkTab(
            [
                {
                    "url": (
                        "https://sim.3ue.co/widgetApi/WebsiteOverview/EngagementVisits/"
                        "Table?country=999&keys=secret.example"
                    ),
                    "status": 429,
                    "status_text": "Too Many Requests",
                    "resource_type": "XHR",
                    "protocol": "h2",
                    "headers": {"authorization": "must-not-survive"},
                    "body": "must-not-survive",
                }
            ]
        )
        evidence = mirror_widget_rate_limit_evidence(tab, 7)
        self.assertEqual(evidence["classification"], "mirror_widget_http_429")
        self.assertEqual(evidence["responses"][0]["query_keys"], ["country", "keys"])
        self.assertNotIn("url", evidence["responses"][0])
        self.assertNotIn("headers", evidence["responses"][0])
        self.assertNotIn("body", evidence["responses"][0])
        self.assertEqual(
            tab.filters,
            {
                "host": "sim.3ue.co",
                "path_contains": "/widgetApi/",
                "status": 429,
            },
        )

    def test_operator_preferred_node_five_is_not_blind_rotation(self):
        available = [
            "节点1 倍率 X 1 🔖 PRO 全球版",
            "节点5 倍率 X 1 🔖 PRO 全球版",
        ]
        self.assertEqual(node_number(available[1]), 5)
        self.assertEqual(
            preferred_node_label(available[0], available),
            available[1],
        )
        self.assertEqual(
            preferred_node_label(available[1], available),
            available[1],
        )
        self.assertIsNone(
            preferred_node_label(available[0], available[:1])
        )

    def test_node_fallback_uses_each_visible_node_at_most_once(self):
        available = [
            f"节点{number} 倍率 X 1 🔖 PRO 全球版"
            for number in (1, 2, 3, 4, 5)
        ]
        self.assertEqual(
            next_available_node_number(available[0], available, {1}),
            5,
        )
        self.assertEqual(
            next_available_node_number(available[4], available, {5}),
            1,
        )
        self.assertEqual(
            next_available_node_number(
                available[3],
                available,
                {1, 2, 3, 4, 5},
            ),
            None,
        )

    def test_preflight_does_not_switch_away_from_a_bound_x1_pro_node(self):
        tab = FakeDashboardNodeTab()
        closed_state = {
            "current": "节点1 倍率 X 1 🔖 PRO 全球版",
            "available": [],
        }
        with mock.patch(
            "sim_3ue_ui.dashboard_similarweb_node_state",
            return_value=closed_state,
        ):
            result = ensure_dashboard_similarweb_node(tab, preferred=5)

        self.assertEqual(result["status"], "already_selected")
        self.assertTrue(result["kept_bound_session_node"])
        self.assertEqual(node_number(result["after"]), 1)
        self.assertFalse(result["changed"])
        self.assertEqual(tab.sent, [])

    def test_preflight_keeps_current_node_when_five_is_not_visible(self):
        tab = FakeDashboardNodeTab()
        closed_state = {
            "current": "节点16 倍率 X 1 🔖 GURU 地区数据库 BD VN ✅",
            "available": [],
        }
        opened_state = {
            "current": "节点16 倍率 X 1 🔖 GURU 地区数据库 BD VN ✅",
            "available": ["节点1 倍率 X 1 🔖 PRO 全球版"],
        }
        with mock.patch(
            "sim_3ue_ui.dashboard_similarweb_node_state",
            side_effect=[closed_state, opened_state, closed_state],
        ):
            result = ensure_dashboard_similarweb_node(tab, preferred=5)

        self.assertEqual(result["status"], "preferred_unavailable_kept_current")
        self.assertEqual(node_number(result["after"]), 16)
        self.assertFalse(result["changed"])
        self.assertEqual(
            [entry[1]["key"] for entry in tab.sent],
            ["Escape", "Escape"],
        )

    def test_exact_route_with_stale_previous_site_body_gets_one_reload(self):
        tab = FakeStaleReportTab()
        state = {
            "url": (
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
                "website-performance/*/999/3m?webSource=Total&key=thewhetstone.ai"
            ),
            "text": "网站表现\nbetheauthor.com\n抱歉，未找到",
        }
        with mock.patch("sim_3ue_ui.time.sleep"):
            reloaded = reload_exact_route_if_body_stale(
                tab,
                state,
                "thewhetstone.ai",
            )
        self.assertTrue(reloaded)
        self.assertEqual(
            tab.sent,
            [("Page.reload", {"ignoreCache": False}, 20)],
        )

    def test_bound_target_body_is_never_reloaded(self):
        tab = FakeStaleReportTab()
        state = {
            "url": (
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
                "website-performance/*/999/3m?webSource=Total&key=thewhetstone.ai"
            ),
            "text": "网站表现\nthewhetstone.ai\n抱歉，未找到",
        }
        self.assertFalse(
            reload_exact_route_if_body_stale(tab, state, "thewhetstone.ai")
        )
        self.assertEqual(tab.sent, [])

    def test_search_overview_or_website_keywords_body_is_never_reloaded(self):
        tab = FakeStaleReportTab()
        overview = {
            "url": (
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
                "search-overview/*/999/1m?webSource=Total&key=nobg.space"
            ),
            "text": "搜索概况\nnobg.space\n热门非品牌关键词",
        }
        keywords = {
            "url": (
                "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
                "website-keyword-v2/?key=nobg.space"
            ),
            "text": "关键词\nnobg.space\npng maker",
        }
        self.assertTrue(
            selected_website_report_ready(
                overview["url"], overview["text"], "nobg.space"
            )
        )
        self.assertTrue(
            selected_website_report_ready(
                keywords["url"], keywords["text"], "nobg.space"
            )
        )
        self.assertFalse(
            selected_website_report_ready(
                overview["url"], overview["text"], "other.com"
            )
        )
        self.assertFalse(reload_exact_route_if_body_stale(tab, overview, "nobg.space"))
        self.assertFalse(reload_exact_route_if_body_stale(tab, keywords, "nobg.space"))
        self.assertEqual(tab.sent, [])

    def test_select_skips_quick_search_when_already_on_website_keywords(self):
        url = (
            "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
            "website-keyword-v2/?key=nobg.space"
        )
        tab = mock.Mock()
        tab.js.return_value = {
            "url": url,
            "text": "网站关键词\nnobg.space\npng maker",
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab", return_value=url), mock.patch(
            "sim_3ue_ui.open_header_quick_search"
        ) as open_search:
            result = select_exact_website(tab, "nobg.space", timeout=1)
        open_search.assert_not_called()
        self.assertEqual(result["selection_mode"], "already_bound")
        self.assertEqual(result["final_url"], url)

    def test_select_skips_quick_search_when_already_bound(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
            "search-overview/*/999/1m?webSource=Total&key=nobg.space"
        )
        tab = mock.Mock()
        tab.js.return_value = {
            "url": url,
            "text": "搜索概况\nnobg.space\n热门非品牌关键词",
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab", return_value=url), mock.patch(
            "sim_3ue_ui.open_header_quick_search"
        ) as open_search:
            result = select_exact_website(tab, "nobg.space", timeout=1)
        open_search.assert_not_called()
        self.assertEqual(result["selection_mode"], "already_bound")
        self.assertEqual(result["final_url"], url)

    def test_select_accepts_search_overview_without_waiting_for_performance(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
            "search-overview/*/999/1m?webSource=Total&key=livefontgenerator.com"
        )
        href_reads = {"n": 0}

        def js(expression, timeout=20):
            if "location.href" in expression:
                href_reads["n"] += 1
                if href_reads["n"] == 1:
                    return {
                        "url": (
                            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
                            "overview/website-performance/*/999/1m?webSource=Total&key=old.com"
                        ),
                        "text": "网站表现\nold.com",
                    }
                return {
                    "url": url,
                    "text": "搜索概况\nlivefontgenerator.com\n热门非品牌关键词",
                }
            return True

        tab = mock.Mock()
        tab.network_response_cursor.return_value = 0
        tab.js.side_effect = js
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.open_header_quick_search", return_value=True
        ), mock.patch(
            "sim_3ue_ui.website_suggestion_section_present", return_value=True
        ), mock.patch(
            "sim_3ue_ui.read_quick_search_value", return_value=""
        ), mock.patch(
            "sim_3ue_ui.preserve_or_replace_quick_search_value",
            return_value="livefontgenerator.com",
        ), mock.patch(
            "sim_3ue_ui.exact_website_row_count", return_value=1
        ), mock.patch(
            "sim_3ue_ui.click_exact_website_row", return_value=True
        ), mock.patch(
            "sim_3ue_ui.raise_for_mirror_widget_rate_limit"
        ), mock.patch("sim_3ue_ui.time.sleep"):
            result = select_exact_website(tab, "livefontgenerator.com", timeout=1)
        self.assertEqual(result["selection_mode"], "quick_search_exact_website_click")
        self.assertIn("search-overview", result["final_url"])
        self.assertNotIn("website-performance", result["final_url"])

    def test_similarweb_card_is_parsed_without_guessing_percent_semantics(self):
        result = parse_dashboard_quota(
            """SEO Tools (2个)
Similarweb
启用时间
2026-08-17 18:05
到期时间
2026-09-16 18:01
剩余天数
30 天
API 今日配额
4%
选择节点
节点2 倍率 X 1 PRO 全球版
选择语言
简体中文
打开
SEMRUSH
API 今日配额
0%
请勿使用自动化工具访问Semrush Similarweb
注意: 同一时间内仅限 1 台设备访问
"""
        )
        self.assertEqual(result["status"], "rendered")
        self.assertEqual(result["api_quota_displayed_percent"], 4.0)
        self.assertEqual(result["api_quota_percent_semantics"], "unknown")
        self.assertIsNone(result["api_quota_used_percent"])
        self.assertIsNone(result["api_quota_available"])
        self.assertEqual(result["node"], "节点2 倍率 X 1 PRO 全球版")
        self.assertTrue(result["automation_prohibited_notice_present"])
        self.assertTrue(result["single_device_notice_present"])

    def test_fraction_zero_of_limit_is_unused_and_available(self):
        result = parse_dashboard_quota(
            """Similarweb
启用时间
2026-08-17 18:05
到期时间
2026-09-16 18:01
剩余天数
7 天
API 今日配额
0 / 10000
选择节点
节点7 倍率 X 1 PRO 全球版
打开
"""
        )
        self.assertEqual(result["status"], "rendered")
        self.assertEqual(result["api_quota_displayed"], "0 / 10000")
        self.assertEqual(result["api_quota_used"], 0)
        self.assertEqual(result["api_quota_limit"], 10000)
        self.assertTrue(result["api_quota_available"])
        self.assertFalse(result["explicit_quota_exhaustion_marker"])

    def test_fraction_ten_of_limit_records_used_points(self):
        result = parse_dashboard_quota("Similarweb\nAPI 今日配额\n10 / 10000")
        self.assertEqual(result["api_quota_displayed"], "10 / 10000")
        self.assertEqual(result["api_quota_used"], 10)
        self.assertEqual(result["api_quota_limit"], 10000)
        self.assertTrue(result["api_quota_available"])
        self.assertIsNone(result["api_quota_displayed_percent"])

    def test_zero_percent_is_used_zero_and_available(self):
        result = parse_dashboard_quota("API 今日配额\n0%")
        self.assertEqual(result["status"], "rendered")
        self.assertEqual(result["api_quota_displayed"], "0%")
        self.assertEqual(result["api_quota_displayed_percent"], 0.0)
        self.assertEqual(result["api_quota_percent_semantics"], "used_percent")
        self.assertEqual(result["api_quota_used_percent"], 0.0)
        self.assertTrue(result["api_quota_available"])
        self.assertFalse(result["explicit_quota_exhaustion_marker"])
        self.assertNotEqual(result["api_quota_percent_semantics"], "unknown")
        self.assertNotEqual(result["api_quota_percent_semantics"], "exhausted")

    def test_percent_alone_is_not_promoted_to_exhaustion(self):
        result = parse_dashboard_quota("Similarweb\nAPI 今日配额\n100%")
        self.assertEqual(result["api_quota_displayed_percent"], 100.0)
        self.assertEqual(result["api_quota_percent_semantics"], "unknown")
        self.assertIsNone(result["api_quota_available"])
        self.assertFalse(result["explicit_quota_exhaustion_marker"])

    def test_exhaustion_notice_outside_subscription_card_is_detected(self):
        result = parse_dashboard_quota(
            "\n".join(
                [
                    "Similarweb",
                    "API 今日配额",
                    "100%",
                    *[f"card filler {index}" for index in range(50)],
                    "提示",
                    "similarweb 今日配额已经耗尽,暂时无法使用",
                ]
            )
        )
        self.assertEqual(result["api_quota_displayed_percent"], 100.0)
        self.assertTrue(result["explicit_quota_exhaustion_marker"])

    def test_sidebar_candidate_requires_one_exact_visible_control(self):
        chosen = choose_sidebar_candidate(
            [
                {
                    "text": "搜索",
                    "href": (
                        "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
                        "search-overview/*/999/3m?key=recipal.com"
                    ),
                    "tag": "a",
                    "role": None,
                }
            ],
            ("搜索", "Search"),
            ("search-overview",),
        )
        self.assertEqual(chosen["text"], "搜索")
        self.assertIn("search-overview", chosen["href"])

    def test_ambiguous_sidebar_rows_are_rejected_without_fuzzy_fallback(self):
        self.assertIsNone(
            choose_sidebar_candidate(
                [
                    {"text": "搜索", "href": "https://sim.3ue.co/#/other", "tag": "a"},
                    {"text": "搜索", "href": "https://sim.3ue.co/#/also", "tag": "a"},
                ],
                ("搜索", "Search"),
                ("search-overview",),
            )
        )

    def test_duplicate_labels_are_uniquified_only_by_the_target_route(self):
        chosen = choose_sidebar_candidate(
            [
                {"text": "流量来源渠道", "href": "https://sim.3ue.co/#/other", "tag": "a"},
                {
                    "text": "流量来源渠道",
                    "href": (
                        "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
                        "traffic-overview/*/999/3m?key=recipal.com"
                    ),
                    "tag": "a",
                },
            ],
            ("流量来源渠道", "Traffic Channels"),
            ("traffic-overview",),
        )
        self.assertIn("traffic-overview", chosen["href"])

    def test_foreign_host_sidebar_href_is_rejected(self):
        self.assertIsNone(
            choose_sidebar_candidate(
                [
                    {
                        "text": "搜索",
                        "href": "https://example.com/#/search-overview",
                        "tag": "a",
                    }
                ],
                ("搜索", "Search"),
                ("search-overview",),
            )
        )

    def test_official_hash_template_href_is_treated_as_same_tab_sidebar(self):
        chosen = choose_sidebar_candidate(
            [
                {
                    "text": "搜索",
                    "href": (
                        "https://pro.similarweb.com/#/digitalsuite/websiteanalysis/"
                        "search-overview/*/999/3m?webSource=Total&key=recipal.com"
                        "&performanceOverTimeChartCurrency=USD"
                    ),
                    "tag": "a",
                    "role": None,
                }
            ],
            ("搜索", "Search"),
            ("search-overview",),
        )
        self.assertIsNotNone(chosen)
        self.assertTrue(chosen["href"].startswith("#/digitalsuite/websiteanalysis/search-overview"))

    def test_sidebar_listing_prefers_href_attribute_over_resolved_host(self):
        tab = FakeExactWebsiteTab(
            [
                {
                    "text": "搜索",
                    "href": "#/digitalsuite/websiteanalysis/search-overview/*/999/3m?key=recipal.com",
                    "tag": "a",
                    "role": None,
                }
            ]
        )
        rows = list_visible_sidebar_candidates(tab, ("搜索", "Search"))
        self.assertEqual(rows[0]["href"].startswith("#/"), True)
        self.assertIn("getAttribute('href')", tab.expressions[0])
        self.assertLess(
            tab.expressions[0].index("getAttribute('href')"),
            tab.expressions[0].index("node.href"),
        )

    def test_website_performance_is_a_sidebar_report(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
            "overview/website-performance/*/999/3m?webSource=Total&key=parallel.ai"
        )
        self.assertIn("website_performance", MIRROR_SIDEBAR_REPORTS)
        self.assertTrue(report_url_is_target(url, "website_performance", "parallel.ai"))
        self.assertFalse(report_url_is_target(url, "search_overview", "parallel.ai"))

    def test_website_keywords_is_a_sidebar_report_and_skips_click_when_bound(self):
        url = (
            "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
            "website-keyword-v2/?webSource=Desktop&key=parallel.ai"
        )
        self.assertIn("website_keywords", MIRROR_SIDEBAR_REPORTS)
        self.assertTrue(report_url_is_target(url, "website_keywords", "parallel.ai"))
        self.assertFalse(report_url_is_target(url, "search_overview", "parallel.ai"))
        tab = mock.Mock()
        with mock.patch("sim_3ue_ui.require_mirror_tab", return_value=url), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            return_value={
                "url": url,
                "text": "网站关键词\nparallel.ai\nKeyword",
                "title": "网站关键词",
            },
        ), mock.patch("sim_3ue_ui.click_sidebar_candidate") as click:
            result = navigate_mirror_report_via_sidebar(
                tab, "website_keywords", "parallel.ai", timeout=1
            )
        click.assert_not_called()
        self.assertFalse(result["clicked"])
        self.assertEqual(result["report"], "website_keywords")

    def test_already_on_target_report_does_not_click(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
            "search-overview/*/999/3m?webSource=Total&key=recipal.com"
        )
        self.assertTrue(report_url_is_target(url, "search_overview", "recipal.com"))
        tab = mock.Mock()
        with mock.patch("sim_3ue_ui.require_mirror_tab", return_value=url), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            return_value={
                "url": url,
                "text": "搜索概况\nrecipal.com\n热门非品牌关键词",
                "title": "搜索概况",
            },
        ), mock.patch("sim_3ue_ui.click_sidebar_candidate") as click:
            result = navigate_mirror_report_via_sidebar(
                tab,
                "search_overview",
                "recipal.com",
                timeout=1,
            )
        click.assert_not_called()
        self.assertFalse(result["clicked"])
        self.assertEqual(result["navigation_mode"], "mirror_sidebar_click")

    def test_unbound_domain_is_rejected_before_any_sidebar_click(self):
        tab = mock.Mock()
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            return_value={
                "url": (
                    "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
                    "website-performance/*/999/3m?webSource=Total&key=other.com"
                ),
                "text": "网站表现\nother.com",
                "title": "网站表现",
            },
        ), mock.patch("sim_3ue_ui.click_sidebar_candidate") as click:
            with self.assertRaises(MirrorSidebarNavigationError) as raised:
                navigate_mirror_report_via_sidebar(
                    tab,
                    "search_overview",
                    "recipal.com",
                    timeout=1,
                )
        click.assert_not_called()
        self.assertEqual(raised.exception.diagnostic["phase"], "current_key_not_bound")
        self.assertFalse(raised.exception.diagnostic["clicked"])

    def test_sidebar_click_accepts_official_href_as_hash_identity(self):
        tab = mock.Mock()
        tab.js.return_value = True
        ok = click_sidebar_candidate(
            tab,
            {
                "text": "搜索",
                "href": (
                    "#/digitalsuite/websiteanalysis/search-overview/"
                    "*/999/3m?webSource=Total&key=parallel.ai"
                ),
            },
        )
        self.assertTrue(ok)
        expression = tab.js.call_args.args[0]
        self.assertIn("pro.similarweb.com", expression)
        self.assertIn("ident(", expression)
        self.assertIn(
            "#/digitalsuite/websiteanalysis/search-overview",
            expression,
        )

    def test_one_exact_sidebar_row_is_clicked_once(self):
        start = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
            "website-performance/*/999/3m?webSource=Total&key=recipal.com"
        )
        target = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/"
            "search-overview/*/999/3m?webSource=Total&key=recipal.com"
        )
        tab = mock.Mock()
        chosen = {
            "text": "搜索",
            "href": target,
            "tag": "a",
            "role": None,
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.list_visible_sidebar_candidates",
            return_value=[chosen],
        ), mock.patch(
            "sim_3ue_ui.click_sidebar_candidate",
            return_value=True,
        ) as click, mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            side_effect=[
                {"url": start, "text": "网站表现\nrecipal.com", "title": "网站表现"},
                {
                    "url": target,
                    "text": "搜索概况\nrecipal.com\n热门非品牌关键词",
                    "title": "搜索概况",
                },
            ],
        ), mock.patch("sim_3ue_ui.time.sleep"):
            result = navigate_mirror_report_via_sidebar(
                tab,
                "search_overview",
                "recipal.com",
                timeout=5,
            )
        click.assert_called_once()
        clicked_candidate = click.call_args.args[1]
        self.assertEqual(clicked_candidate["text"], "搜索")
        self.assertTrue(
            clicked_candidate["href"].startswith(
                "#/digitalsuite/websiteanalysis/search-overview"
            )
        )
        self.assertTrue(result["clicked"])
        self.assertEqual(result["final_url"], target)

    def test_unbound_route_after_click_is_rejected(self):
        start = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
            "website-performance/*/999/3m?webSource=Total&key=recipal.com"
        )
        tab = mock.Mock()
        chosen = {
            "text": "搜索",
            "href": "https://sim.3ue.co/#/search-overview?key=recipal.com",
            "tag": "a",
        }
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.list_visible_sidebar_candidates",
            return_value=[chosen],
        ), mock.patch(
            "sim_3ue_ui.click_sidebar_candidate",
            return_value=True,
        ), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            return_value={
                "url": start,
                "text": "网站表现\nrecipal.com",
                "title": "网站表现",
            },
        ), mock.patch("sim_3ue_ui.time.sleep"):
            with self.assertRaises(MirrorSidebarNavigationError) as raised:
                navigate_mirror_report_via_sidebar(
                    tab,
                    "search_overview",
                    "recipal.com",
                    timeout=0.001,
                )
        self.assertEqual(
            raised.exception.diagnostic["phase"],
            "route_or_body_unbound_after_click",
        )
        self.assertTrue(raised.exception.diagnostic["clicked"])

    def test_widget_api_only_appears_in_the_passive_429_observer(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(
            os.path.join(os.path.dirname(here), "scripts", "sim_3ue_ui.py"),
            encoding="utf-8",
        ) as handle:
            ui_source = handle.read()
        allowed = (
            'path_contains="/widgetApi/"',
            "mirror widget HTTP 429",
            "mirror widget API returned HTTP 429",
        )
        for index, line in enumerate(ui_source.splitlines(), 1):
            if "/widgetApi/" not in line and "widgetApi" not in line:
                continue
            self.assertTrue(
                any(token in line for token in allowed),
                msg=f"unexpected widgetApi usage at line {index}: {line}",
            )
        self.assertNotIn("Page.navigate", ui_source)
        self.assertNotIn("widgetApi/", navigate_mirror_report_via_sidebar.__doc__ or "")

    def test_stale_app_subdomain_key_is_unbound_for_root_host(self):
        url = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/"
            "*/999/1m?webSource=Total&key=app.alphametri.co"
            "&performanceOverTimeChartCurrency=USD"
        )
        href = (
            "#/digitalsuite/websiteanalysis/search-overview/*/999/1m"
            "?webSource=Total&key=app.alphametri.co"
            "&performanceOverTimeChartCurrency=USD"
        )
        self.assertEqual(sidebar_href_key(href), "app.alphametri.co")
        self.assertTrue(sidebar_href_conflicts_with_domain(href, "alphametri.co"))
        self.assertFalse(current_key_is_bound(url, "alphametri.co"))
        self.assertFalse(report_url_is_target(url, "search_overview", "alphametri.co"))
        self.assertEqual(
            website_report_bind_status(url, "alphametri.co", "search_overview"),
            "unbound",
        )

    def test_navigate_rejects_stale_sidebar_href_key_without_click(self):
        start = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
            "website-performance/*/999/1m?webSource=Total&key=alphametri.co"
        )
        chosen = {
            "text": "搜索",
            "href": (
                "#/digitalsuite/websiteanalysis/search-overview/*/999/1m"
                "?webSource=Total&key=app.alphametri.co"
                "&performanceOverTimeChartCurrency=USD"
            ),
            "tag": "a",
            "role": None,
        }
        tab = mock.Mock()
        with mock.patch("sim_3ue_ui.require_mirror_tab"), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            return_value={
                "url": start,
                "text": "网站表现\nalphametri.co",
                "title": "网站表现",
            },
        ), mock.patch(
            "sim_3ue_ui.list_visible_sidebar_candidates",
            return_value=[chosen],
        ), mock.patch("sim_3ue_ui.click_sidebar_candidate") as click:
            with self.assertRaises(MirrorSidebarNavigationError) as raised:
                navigate_mirror_report_via_sidebar(
                    tab,
                    "search_overview",
                    "alphametri.co",
                    timeout=1,
                )
        click.assert_not_called()
        self.assertEqual(raised.exception.diagnostic["phase"], "sidebar_href_stale_key")
        self.assertFalse(raised.exception.diagnostic["clicked"])
        self.assertEqual(
            raised.exception.diagnostic["chosen"]["href"],
            chosen["href"],
        )

    def test_click_dashboard_similarweb_open_requires_dash_and_ok(self):
        class FakeDash:
            def __init__(self, href, result):
                self.href = href
                self.result = result
                self.exprs = []

            def js(self, expr, timeout=20):
                self.exprs.append(expr)
                if "location.href" in expr:
                    return self.href
                return self.result

        ok_tab = FakeDash("https://dash.3ue.co/zh-Hans/#/page/m/home", {"ok": True})
        self.assertEqual(click_dashboard_similarweb_open(ok_tab)["ok"], True)
        with self.assertRaises(MirrorUiError):
            click_dashboard_similarweb_open(
                FakeDash("https://sim.3ue.co/#/activation/home", {"ok": True})
            )
        with self.assertRaises(MirrorUiError):
            click_dashboard_similarweb_open(
                FakeDash("https://dash.3ue.co/zh-Hans/#/page/m/home", {"ok": False, "reason": "no-open"})
            )


class FakeWebsiteKeywordsHashTab:
    def __init__(self, url):
        self.url = url
        self.sent = []

    def js(self, expression, timeout=20):
        expr = str(expression)
        if "location.hash" in expr:
            import json
            import re
            import urllib.parse

            match = re.search(r"location\.hash=(.+);return", expr)
            hashed = json.loads(match.group(1))
            parsed = urllib.parse.urlsplit(self.url)
            self.url = urllib.parse.urlunsplit(
                (
                    parsed.scheme,
                    parsed.netloc,
                    parsed.path,
                    parsed.query,
                    str(hashed).lstrip("#"),
                )
            )
            return self.url
        if "innerText" in expr:
            keys = hash_route_query_params(self.url).get("key") or []
            host = keys[0] if len(keys) == 1 else ""
            return {
                "url": self.url,
                "text": f"{host}\n域\n关键词 (10)\n规模",
                "title": "查找关键词",
            }
        if "location.href" in expr:
            return self.url
        return None

    def send(self, method, params, timeout=20):
        self.sent.append((method, params, timeout))
        return {}


class WebsiteKeywordsQuotaPathTest(unittest.TestCase):
    WK_A = (
        "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
        "website-keyword-v2/*/999/1m?key=a.com&IncludeNoneBranded=true"
        "&selectedPageTab=Organic"
    )

    def test_rewrite_website_keywords_hash_key_only_changes_key(self):
        out = rewrite_website_keywords_hash_key(self.WK_A, "b.com")
        self.assertTrue(is_website_keywords_route(out))
        params = hash_route_query_params(out)
        self.assertEqual(params.get("key"), ["b.com"])
        self.assertEqual(params.get("IncludeNoneBranded"), ["true"])
        self.assertEqual(params.get("selectedPageTab"), ["Organic"])
        self.assertNotIn("website-performance", out)
        self.assertNotIn("key=a.com", out)

    def test_rewrite_updates_pagefilter_url_but_keeps_search_type(self):
        url = (
            "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
            "website-keyword-v2/*/999/1m?key=a.com&pageFilter=%5B%7B%22url%22%3A%22a.com%22%2C%22searchType%22%3A%22domain%22%7D%5D"
            "&IncludeNoneBranded=true&selectedPageTab=Organic"
        )
        out = rewrite_website_keywords_hash_key(url, "b.com")
        params = hash_route_query_params(out)
        self.assertEqual(params.get("key"), ["b.com"])
        filt = json.loads(params["pageFilter"][0])
        self.assertEqual(filt[0]["url"], "b.com")
        self.assertEqual(filt[0]["searchType"], "domain")
        self.assertNotIn("website-performance", out)

    def test_rewrite_forces_organic_nonbrand_and_subdomain_search_type(self):
        url = (
            "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
            "website-keyword-v2/*/999/1m?key=a.com&webSource=Total"
        )
        out = rewrite_website_keywords_hash_key(url, "help.bfl.ai")
        params = hash_route_query_params(out)
        self.assertEqual(params.get("key"), ["help.bfl.ai"])
        self.assertEqual(params.get("IncludeNoneBranded"), ["true"])
        self.assertEqual(params.get("selectedPageTab"), ["Organic"])
        self.assertEqual(website_keywords_search_type("help.bfl.ai"), "subdomain")
        self.assertEqual(website_keywords_search_type("yuzutime.io"), "domain")
        filt = json.loads(params["pageFilter"][0])
        self.assertEqual(filt[0]["url"], "help.bfl.ai")
        self.assertEqual(filt[0]["searchType"], "subdomain")

    def test_forbidden_findword_urls_are_not_website_keywords_captures(self):
        host = "sample.com"
        wk = (
            "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
            f"website-keyword-v2/?key={host}&IncludeNoneBranded=true"
        )
        self.assertTrue(website_keywords_capture_url(wk, host))
        self.assertFalse(
            website_keywords_capture_url(
                "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
                f"website-performance/*/999/1m?key={host}",
                host,
            )
        )
        self.assertFalse(
            website_keywords_capture_url(
                "https://sim.3ue.co/#/organicsearch/pageAnalysis/"
                f"landing-pages-v2/*/999/1m?key={host}",
                host,
            )
        )
        self.assertFalse(
            website_keywords_capture_url(
                f"https://sim.3ue.co/#/keywords/analyze/overview_2?keyword=foo&key={host}",
                host,
            )
        )
        self.assertFalse(
            website_keywords_capture_url(
                "https://sim.3ue.co/#/organicsearch/websiteanalysis/home",
                host,
            )
        )
        self.assertTrue(
            forbidden_findword_capture_url(
                "https://sim.3ue.co/#/organicsearch/websiteanalysis/home"
            )
        )

    def test_bind_on_website_keywords_does_not_open_header_quick_search(self):
        tab = FakeWebsiteKeywordsHashTab(self.WK_A)
        with mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            side_effect=AssertionError("header Quick Search must not run on WK hash switch"),
        ), mock.patch("sim_3ue_ui.time.sleep"):
            result = bind_website_keywords_host(tab, "b.com", timeout=1)
        self.assertEqual(result["selection_mode"], "hash_key")
        self.assertEqual(hash_route_query_params(result["final_url"]).get("key"), ["b.com"])
        self.assertIn("website-keyword", result["final_url"])
        self.assertNotIn("website-performance", result["final_url"])
        self.assertEqual(tab.sent, [])

    def test_chip_only_body_is_not_website_keywords_ready(self):
        from sim_3ue_ui import (
            _website_keywords_body_ready,
            website_keywords_empty_table,
            website_keywords_host_chip,
        )
        self.assertFalse(
            _website_keywords_body_ready("快速搜索\nb.com\n域\n添加网站", "b.com")
        )
        self.assertTrue(
            _website_keywords_body_ready("b.com\n域\n关键词 (31)\n规模", "b.com")
        )
        self.assertTrue(
            _website_keywords_body_ready("geotoolbox.ai\n域\n关键词 (1,237)\n规模", "geotoolbox.ai")
        )
        self.assertTrue(
            _website_keywords_body_ready("b.com\n域\n似乎没有足够的数据", "b.com")
        )
        self.assertTrue(website_keywords_host_chip("ai.imychat.com\n子域名", "ai.imychat.com"))
        self.assertFalse(website_keywords_host_chip("ai.imychat.com\n子域名", "imychat.com"))
        self.assertTrue(website_keywords_host_chip("imychat.com\n域", "imychat.com"))
        self.assertFalse(
            website_keywords_empty_table("imychat.com\n域\n动态点击量", "imychat.com")
        )
        self.assertTrue(
            website_keywords_empty_table(
                "console.code0.ai\n子域名\n似乎没有足够的数据。",
                "console.code0.ai",
            )
        )

    def test_hash_key_without_body_bind_is_not_selected(self):
        tab = FakeWebsiteKeywordsHashTab(self.WK_A)

        def stale_js(expression, timeout=20):
            expr = str(expression)
            if "location.hash" in expr:
                return FakeWebsiteKeywordsHashTab.js(tab, expression, timeout)
            if "innerText" in expr:
                return {
                    "url": tab.url,
                    "text": "关键词\na.com",
                    "title": "查找关键词",
                }
            if "location.href" in expr:
                return tab.url
            return None

        tab.js = stale_js
        with mock.patch(
            "sim_3ue_ui.open_header_quick_search",
            side_effect=AssertionError("empty-shell hash must not pretend success via QS"),
        ), mock.patch(
            "sim_3ue_ui.click_website_keywords_site_chip",
            return_value=False,
        ), mock.patch("sim_3ue_ui.time.sleep"), mock.patch(
            "sim_3ue_ui._quick_search_click_exact_website",
            side_effect=MirrorUiError("qs blocked"),
        ):
            with self.assertRaises(MirrorUiError):
                bind_website_keywords_host(tab, "b.com", timeout=0.01)

    def test_bind_hashes_to_wk_as_soon_as_key_binds_without_performance_ready(self):
        start = "https://sim.3ue.co/#/activation/home"
        perf = (
            "https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/"
            "website-performance/*/999/1m?webSource=Total&key=b.com"
        )
        phase = {"url": start, "text": "激活设置页面"}

        def read(_tab):
            return {"url": phase["url"], "text": phase["text"], "title": ""}

        def click(_tab, _domain, _timeout):
            phase["url"] = perf
            phase["text"] = "加载中"

        def apply(_tab, url):
            phase["url"] = url
            phase["text"] = "b.com\n域\n关键词 (10)\n规模"
            return url

        tab = mock.Mock()
        with mock.patch("sim_3ue_ui.require_mirror_tab", return_value=start), mock.patch(
            "sim_3ue_ui.read_mirror_report_state",
            side_effect=read,
        ), mock.patch(
            "sim_3ue_ui._quick_search_click_exact_website",
            side_effect=click,
        ), mock.patch(
            "sim_3ue_ui.apply_location_hash",
            side_effect=apply,
        ) as hashed, mock.patch(
            "sim_3ue_ui.selected_website_report_ready",
            side_effect=AssertionError("must not wait for website-performance ready"),
        ), mock.patch("sim_3ue_ui.time.sleep"):
            result = bind_website_keywords_host(tab, "b.com", timeout=1)
        hashed.assert_called()
        self.assertIn("website-keyword", result["final_url"])
        self.assertNotIn("website-performance", result["final_url"])
        self.assertEqual(
            result["selection_mode"], "quick_search_then_website_keywords"
        )

    def test_apply_location_hash_does_not_page_navigate(self):
        tab = FakeWebsiteKeywordsHashTab(self.WK_A)
        out = apply_location_hash(tab, website_keywords_hash_for_host("b.com"))
        self.assertIn("key=b.com", out)
        self.assertEqual(tab.sent, [])


if __name__ == "__main__":
    unittest.main()
