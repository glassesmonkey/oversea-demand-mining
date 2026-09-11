#!/usr/bin/env python3

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

from sem_3ue_ui import (  # noqa: E402
    SemrushUiError,
    _select_search_js,
    database_from_url,
    ensure_semrush_database,
    input_fully_selected,
    replace_search_input,
    submit_keyword_overview,
)


class Sem3ueUiTest(unittest.TestCase):
    def test_unbound_keyword_types_then_clicks_analyze(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            "https://sem.3ue.co/analytics/keywordoverview/?q=ingredient+checker&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=ingredient+checker&db=us",
            {"value": "ingredient checker", "start": 0, "end": 18},
            "youtube to mp4",
            True,
        ]
        tab.send.return_value = {}
        self.assertEqual(submit_keyword_overview(tab, "youtube to mp4"), "search_bar_analyze")
        self.assertTrue(any("insertText" in str(call) for call in tab.send.call_args_list))

    def test_bound_report_is_not_researched(self):
        tab = mock.Mock()
        tab.js.return_value = (
            "https://sem.3ue.co/analytics/keywordoverview/?q=ingredient+checker&db=us"
        )
        self.assertEqual(
            submit_keyword_overview(tab, "ingredient checker"),
            "reuse_current_bound_report",
        )
        tab.send.assert_not_called()

    def test_incomplete_selection_retries_then_meta_selects(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            {"value": "ingredient checker", "start": 18, "end": 18},
            {"value": "ingredient checker", "start": 18, "end": 18},
            {"value": "ingredient checker", "start": 0, "end": 18},
            "youtube to mp4",
        ]
        tab.send.return_value = {}
        with mock.patch("sem_3ue_ui.time.sleep"):
            observed = replace_search_input(tab, "youtube to mp4")
        self.assertEqual(observed, "youtube to mp4")
        self.assertTrue(any("dispatchKeyEvent" in str(call) for call in tab.send.call_args_list))

    def test_select_js_uses_json_quoted_selectors(self):
        script = _select_search_js()
        self.assertIn('[data-test=\\"searchbar_input\\"]', script)
        self.assertIn('input[placeholder=\\"输入网站或关键词\\"]', script)
        self.assertNotIn("placeholder='输入", script)

    def test_full_selection_is_zero_to_length(self):
        self.assertTrue(input_fully_selected({"value": "ab", "start": 0, "end": 2}))
        self.assertFalse(input_fully_selected({"value": "ab", "start": 2, "end": 2}))

    def test_database_from_url_reads_db_param(self):
        self.assertEqual(
            database_from_url(
                "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us"
            ),
            "us",
        )
        self.assertEqual(
            database_from_url(
                "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca"
            ),
            "ca",
        )

    def test_ensure_skips_when_already_on_target_database(self):
        tab = mock.Mock()
        tab.js.return_value = (
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us"
        )
        self.assertEqual(ensure_semrush_database(tab, "us"), "already_selected")

    def test_ensure_waits_when_overview_url_has_no_db_yet(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            "https://sem.3ue.co/analytics/keywordoverview/?q=qr+code+generator",
            {"ok": False, "n": 0},
            "https://sem.3ue.co/analytics/keywordoverview/?q=qr+code+generator&db=us",
        ]
        with mock.patch("sem_3ue_ui.time.sleep"):
            self.assertEqual(ensure_semrush_database(tab, "us"), "already_selected")

    def test_wrong_database_does_not_reuse_bound_keyword(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            {"ok": True},
            {"ok": True},
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
            {"value": "html to pdf", "start": 0, "end": 11},
            "audio enhancer",
            True,
            "https://sem.3ue.co/analytics/keywordoverview/?q=audio+enhancer&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=audio+enhancer&db=us",
        ]
        tab.send.return_value = {}
        with mock.patch("sem_3ue_ui.time.sleep"):
            mode = submit_keyword_overview(tab, "audio enhancer", "us")
        self.assertEqual(mode, "search_bar_analyze")

    def test_home_page_searches_before_database_chip(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            "https://sem.3ue.co/home/",
            "https://sem.3ue.co/home/",
            {"value": "", "start": 0, "end": 0},
            "qr code generator",
            True,
            "https://sem.3ue.co/analytics/keywordoverview/?q=qr+code+generator&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=qr+code+generator&db=us",
        ]
        tab.send.return_value = {}
        with mock.patch("sem_3ue_ui.time.sleep"):
            mode = submit_keyword_overview(tab, "qr code generator", "us")
        self.assertEqual(mode, "search_bar_analyze")
        self.assertTrue(any("insertText" in str(call) for call in tab.send.call_args_list))

    def test_same_keyword_wrong_db_switches_without_retyping(self):
        tab = mock.Mock()
        tab.js.side_effect = [
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=ca",
            {"ok": True},
            {"ok": True},
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
            "https://sem.3ue.co/analytics/keywordoverview/?q=html+to+pdf&db=us",
        ]
        tab.send.return_value = {}
        with mock.patch("sem_3ue_ui.time.sleep"):
            mode = submit_keyword_overview(tab, "html to pdf", "us")
        self.assertEqual(mode, "reuse_current_bound_report")
        tab.send.assert_not_called()

    def test_foreign_host_is_rejected_before_typing(self):
        tab = mock.Mock()
        tab.js.return_value = "https://zh.semrush.com/analytics/keywordoverview/?q=x"
        with self.assertRaises(SemrushUiError):
            from sem_3ue_ui import require_mirror_tab

            require_mirror_tab(tab)
