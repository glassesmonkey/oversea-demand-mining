import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from website_keywords import completeness,import_capture,collect_table,collect,classify_website_keywords_result


class WebsiteKeywordsTest(unittest.TestCase):
    def test_classify_rejects_chip_only_ambiguous_table_as_no_data(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=imychat.com&IncludeNoneBranded=true'
        payload=dict(final_url=url,keywords=[],stop_reason='no_new_rows_total_unverified')
        chip_only='搜索广告\nimychat.com\n域\n添加网站以查看关键词差距\n关键词\n动态点击量'
        leftover='搜索广告\nai.imychat.com\n子域名\n似乎没有足够的数据。'
        empty='搜索广告\nconsole.code0.ai\n子域名\n似乎没有足够的数据。\n选择其他过滤器'
        self.assertEqual(classify_website_keywords_result(payload, chip_only, 'imychat.com'), 'unbound')
        self.assertEqual(classify_website_keywords_result(payload, leftover, 'imychat.com'), 'unbound')
        self.assertEqual(
            classify_website_keywords_result(
                dict(final_url=url.replace('imychat.com','console.code0.ai'),keywords=[],stop_reason='ambiguous_or_missing_full_table'),
                empty,
                'console.code0.ai',
            ),
            'no_data',
        )
        self.assertEqual(
            classify_website_keywords_result(dict(final_url=url,keywords=[dict(keyword='chat')]), chip_only, 'imychat.com'),
            'captured',
        )

    def test_keyword_header_accepts_count_suffix(self):
        import re
        from website_keywords import KEYWORD_HEADER_RE
        self.assertTrue(re.match(KEYWORD_HEADER_RE, '关键词 (117)', re.I))
        self.assertTrue(re.match(KEYWORD_HEADER_RE, '关键词 (1,237)', re.I))
        self.assertTrue(re.match(KEYWORD_HEADER_RE, 'Keyword', re.I))
        self.assertFalse(re.match(KEYWORD_HEADER_RE, '规模', re.I))

    def test_100_unique_complete_but_summary_or_duplicates_not_complete(self):
        rows=[dict(keyword=f'word {i}') for i in range(100)]
        self.assertEqual(completeness(rows,report_type='website_keywords',scope_matches=True)['completeness'],'complete')
        self.assertEqual(completeness(rows,report_type='search_overview_summary',scope_matches=True)['completeness'],'partial')
        rows[-1]=rows[0]
        self.assertEqual(completeness(rows,report_type='website_keywords',scope_matches=True)['completeness'],'partial')

    def test_fewer_rows_require_a_real_total_and_confirmed_scope(self):
        rows=[dict(keyword=f'word {i}') for i in range(5)]
        for total,confirmed,expected in [(None,True,'partial'),(5,True,'complete'),(5,False,'partial'),(100,True,'partial')]:
            self.assertEqual(completeness(rows,report_type='website_keywords',scope_matches=confirmed,reported_total=total)['completeness'],expected)
        self.assertEqual(completeness(rows,report_type='website_keywords',scope_matches=True,reported_total=5,stop_reason='quota_exhausted')['completeness'],'partial')

    def test_import_keeps_evidence_and_all_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'export.txt').write_text('word 0\t50\nword 1\t60')
            data=dict(host='sample.com',source_host='sim.3ue.co',
                      final_url='https://sim.3ue.co/#/digitalsuite/websiteanalysis/keywords?key=sample.com',
                      report_type='website_keywords',market='global',window='Jul 2026',filters='organic nonbrand',sort='clicks desc',
                      scope_matches=True,reported_total=2,evidence_files=['export.txt'],
                      keywords=[dict(keyword='word 0',custom='extra'),dict(keyword='word 1')])
            result=import_capture(data,root/'out',base_dir=root)
            dest=Path(result['path']);saved=json.loads((dest/'capture.json').read_text())
            self.assertEqual(saved['keywords'][0]['custom'],'extra')
            self.assertTrue(Path(saved['evidence_files'][0]['path']).exists())
            self.assertTrue(saved['evidence_review_required'])
            data['final_url']=data['final_url'].replace('key=sample.com','key=other.com')
            with self.assertRaises(ValueError):import_capture(data,root/'out',base_dir=root)

    def test_live_path_merges_virtual_rows_and_keeps_all_snapshots(self):
        url='https://sim.3ue.co/#/digitalsuite/websiteanalysis/keywords?key=sample.com'
        def state(start,end):return dict(url=url,text='Keywords',headers=['Keyword','Volume'],rows=[[f'word {i}',str(i+1)] for i in range(start,end)])
        states=[state(0,10),True,state(0,60),True,state(50,100)]
        tab=Mock();tab.js.side_effect=states
        # collect_table imports time locally; patch the shared time module's sleep.
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(len(payload['keywords']),100)
        self.assertEqual(payload['keywords'][-1]['sim_volume'],100)
        self.assertEqual(payload['completeness'],'complete')
        self.assertEqual(len(json.loads(raw)),3)

    def test_collect_selects_then_stays_on_keyword_table(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=sample.com'
        tab=Mock()
        table=dict(url=url,text='网站关键词',headers=['Keyword','Volume'],rows=[[f'word {i}',str(3000+i)] for i in range(100)])
        tab.js.side_effect=[table, True, table]
        with patch('time.sleep'), patch(
            'sim_3ue_ui.read_mirror_report_state',
            return_value={'url': url, 'text': '关键词\nsample.com', 'title': '关键词'},
        ), patch('sim_3ue_ui.select_exact_website') as select, patch(
            'sim_3ue_ui.bind_website_keywords_host'
        ) as bind, patch(
            'sim_3ue_ui.open_header_quick_search'
        ) as quick_search:
            payload, raw = collect(
                tab, 'sample.com', market='global', window='Jul', filters='organic nonbrand',
                sort='clicks desc', scope_confirmed=True, wait=5,
            )
        select.assert_not_called()
        bind.assert_not_called()
        quick_search.assert_not_called()
        self.assertFalse(payload['navigation']['clicked'])
        self.assertEqual(payload['navigation']['navigation_mode'], 'already_on_website_keywords')
        self.assertEqual(payload['report_type'], 'website_keywords')
        self.assertNotIn('website-performance', payload['final_url'])
        self.assertIn('website-keyword', payload['final_url'])
        self.assertEqual(payload['keywords'][0]['sim_volume'], 3000)

    def test_collect_rejects_search_overview_as_full_table(self):
        url='https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/*/999/1m?key=sample.com'
        tab=Mock()
        with patch(
            'sim_3ue_ui.read_mirror_report_state',
            return_value={'url': url, 'text': '搜索概况\nsample.com', 'title': '搜索概况'},
        ), patch(
            'sim_3ue_ui.bind_website_keywords_host',
            return_value=dict(final_url=url, selection_mode='hash_key'),
        ), patch('sim_3ue_ui.select_exact_website') as select, patch('time.sleep'):
            with self.assertRaises(ValueError) as raised:
                collect(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks', wait=1)
        select.assert_not_called()
        self.assertIn('summary', str(raised.exception).lower())

    def test_collect_switches_wk_host_without_header_quick_search(self):
        old='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=a.com&IncludeNoneBranded=true'
        new='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=b.com&IncludeNoneBranded=true'
        tab=Mock()
        table=dict(url=new,text='网站关键词',headers=['Keyword','Volume'],rows=[[f'word {i}',str(3000+i)] for i in range(100)])
        tab.js.side_effect=[table]
        states=iter([
            {'url': old, 'text': '关键词\na.com', 'title': '关键词'},
            {'url': new, 'text': '关键词\nb.com', 'title': '关键词'},
        ])
        with patch('time.sleep'), patch(
            'sim_3ue_ui.read_mirror_report_state',
            side_effect=lambda _tab: next(states),
        ), patch(
            'sim_3ue_ui.bind_website_keywords_host',
            return_value=dict(status='selected', domain='b.com', final_url=new, selection_mode='hash_key'),
        ) as bind, patch('sim_3ue_ui.select_exact_website') as select, patch(
            'sim_3ue_ui.open_header_quick_search'
        ) as quick_search:
            payload, raw = collect(
                tab, 'b.com', market='global', window='Jul', filters='organic nonbrand',
                sort='clicks desc', scope_confirmed=True, wait=5,
            )
        bind.assert_called_once()
        select.assert_not_called()
        quick_search.assert_not_called()
        self.assertEqual(payload['navigation']['navigation_mode'], 'hash_key')
        self.assertFalse(payload['navigation']['clicked'])
        self.assertIn('key=b.com', payload['final_url'])
        self.assertNotIn('website-performance', payload['final_url'])

    def test_collect_table_waits_when_grid_is_not_ready(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=sample.com'
        missing=dict(url=url,text='关键词\nsample.com',error='ambiguous_or_missing_full_table')
        table=dict(url=url,text='Keywords',headers=['关键词 (2)','规模'],rows=[['one','3000'],['two','4000']])
        tab=Mock();tab.js.side_effect=[missing, True, table]
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(payload['captured_count'],2)
        self.assertEqual(payload['completeness'],'complete')

    def test_collect_table_parses_comma_thousands_in_header_count(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=sample.com'
        table=dict(url=url,text='Keywords',headers=['关键词 (1,237)','规模'],rows=[[f'word {i}','3000'] for i in range(100)])
        tab=Mock();tab.js.side_effect=[table]
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(payload['captured_count'],100)
        self.assertEqual(payload['reported_total'],1237)
        self.assertEqual(payload['completeness'],'complete')
        self.assertEqual(tab.js.call_count,1)

    def test_collect_table_uses_header_count_when_fewer_than_100(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=sample.com'
        table=dict(url=url,text='Keywords',headers=['关键词 (4)','规模'],rows=[[f'word {i}','3000'] for i in range(4)])
        tab=Mock();tab.js.side_effect=[table]
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(payload['captured_count'],4)
        self.assertEqual(payload['reported_total'],4)
        self.assertEqual(payload['completeness'],'complete')
        self.assertEqual(tab.js.call_count,1)

    def test_collect_table_does_not_scroll_after_100_unique(self):
        url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=sample.com'
        table=dict(url=url,text='Keywords',headers=['Keyword','Volume'],rows=[[f'word {i}',str(i+1)] for i in range(100)])
        tab=Mock();tab.js.side_effect=[table]
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(len(payload['keywords']),100)
        self.assertEqual(payload['completeness'],'complete')
        self.assertEqual(tab.js.call_count,1)
        self.assertEqual(len(json.loads(raw)),1)

    def test_collect_table_rejects_performance_landing_pages_and_overview(self):
        for url in (
            'https://sim.3ue.co/#/digitalsuite/websiteanalysis/overview/website-performance/*/999/1m?key=sample.com',
            'https://sim.3ue.co/#/organicsearch/pageAnalysis/landing-pages-v2/*/999/1m?key=sample.com',
            'https://sim.3ue.co/#/keywords/analyze/overview_2?keyword=foo&key=sample.com',
        ):
            tab=Mock();tab.js.return_value=dict(url=url,text='Keywords',headers=['Keyword'],rows=[['one']])
            with self.assertRaises(ValueError):
                collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks')

    def test_mid_capture_quota_preserves_rows_but_never_complete(self):
        url='https://sim.3ue.co/#/digitalsuite/websiteanalysis/keywords?key=sample.com'
        first=dict(url=url,text='Keywords',headers=['Keyword','Volume'],rows=[['one','3K']])
        tab=Mock();tab.js.side_effect=[first,True,first,True,dict(url=url,text='今日配额已经耗尽')]
        with patch('time.sleep'):
            payload,raw=collect_table(tab,'sample.com',market='global',window='Jul',filters='organic',sort='clicks',scope_confirmed=True)
        self.assertEqual(payload['completeness'],'partial')
        self.assertEqual(payload['stop_kind'],'quota_exhausted')
        self.assertEqual(payload['captured_count'],1)


if __name__=='__main__':unittest.main()
