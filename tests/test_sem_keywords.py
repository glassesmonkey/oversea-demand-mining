import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import sem_keywords as sem
from research_io import gate_state, provider_lock, safe_url

TEXT='''关键词概览:
schedule maker
美国
桌面设备
2026年9月5日
USD
搜索量
50
关键词难度
36%
全球搜索量
3K
意图
信息
趋势
CPC
$1.62
关键词意见
搜索量
999K
'''
URL='https://sem.3ue.co/analytics/keywordoverview/?q=schedule+maker&db=us'


class SemKeywordsTest(unittest.TestCase):
    def test_parses_global_country_and_does_not_borrow_related_volume(self):
        p=sem.parse_report(TEXT,URL,'schedule maker')
        self.assertEqual(p['sem_global_volume'],3000)
        self.assertEqual(p['sem_country_volume'],50)
        self.assertEqual(p['sem_kd'],36)
        self.assertEqual(p['serp_review_status'],'missing')
        self.assertEqual(sem.parse_report(TEXT.replace('3K','-'),URL,'schedule maker')['kind'],'unsettled')

    def test_loading_wrong_keyword_market_and_host_never_captured(self):
        self.assertEqual(sem.parse_report(TEXT,URL,'wrong keyword')['kind'],'unsettled')
        self.assertEqual(sem.parse_report(TEXT,URL.replace('db=us','db=ca'),'schedule maker')['kind'],'unsettled')
        self.assertEqual(sem.parse_report(TEXT.replace('美国','加拿大'),URL,'schedule maker')['kind'],'unsettled')
        self.assertEqual(sem.parse_report(TEXT,URL.replace('sem.3ue.co','sem.3ue.co.evil.test'),'schedule maker')['stop_kind'],'cross_host')
        self.assertEqual(sem.parse_report(TEXT.replace('3K','关键词难度'),URL,'schedule maker')['kind'],'unsettled')

    def test_quota_and_login_are_not_no_data(self):
        self.assertEqual(sem.parse_report(TEXT+'\n今日配额已经耗尽',URL,'schedule maker')['stop_kind'],'quota_exhausted')
        self.assertEqual(sem.parse_report('请重新登录',URL,'schedule maker')['stop_kind'],'login_required')
        self.assertEqual(gate_state({'stop_kind':'login_required'},today='2099-01-01'),'intervention')
        self.assertEqual(gate_state({'stop_kind':'quota_exhausted','resume_not_before':'2099-01-01'},today='2026-09-05'),'wait')
        self.assertEqual(gate_state({},today='2026-09-05'),'ready')

    def test_collect_waits_for_real_values(self):
        tab=Mock(); states=[dict(url=URL,text=TEXT.replace('3K','-')),dict(url=URL,text=TEXT)]
        tab.js.side_effect=[dict(url=URL,text="home")]+states+[[]]
        with patch('sem_3ue_ui.require_mirror_tab'),patch('sem_3ue_ui.submit_keyword_overview'),patch('sem_keywords.time.sleep'):
            p,raw=sem.collect(tab,'schedule maker',wait=2)
        self.assertEqual(p['kind'],'captured');self.assertIn('3K',raw)

    def test_timeout_skips_keyword_and_continues_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'sem'
            cp = Path(tmp) / 'sem-checkpoint.json'
            calls = []

            def collect(k):
                calls.append(k)
                if k == 'bad':
                    return dict(kind='stop', stop_kind='timeout_or_unrecognized',
                                keyword=k, report_bound=False), 'timeout'
                return sem.parse_report(TEXT, URL, k), TEXT

            r = sem.run_queue(['bad', 'schedule maker'], out, cp, 'us', collect)
            self.assertEqual(calls, ['bad', 'schedule maker'])
            self.assertEqual(r['action'], 'complete')
            self.assertEqual(r['completed'], 1)
            self.assertEqual(r['skipped'], 1)
            self.assertEqual(r['skipped_keywords'], ['bad'])
            self.assertEqual(json.loads(cp.read_text()).get('stop_kind'), None)
            self.assertEqual(gate_state(json.loads(cp.read_text()), today='2026-09-07'), 'ready')

    def test_keep_for_sem_pending_skips_cached_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            (pack / 'screen' / 'source-keywords-v2').mkdir(parents=True)
            (pack / 'screen' / 'source-keywords-v2' / 'keep-for-sem.txt').write_text(
                'schedule maker\nneeds query\n'
            )
            out = pack / 'artifacts' / 'sem_keywords'
            sem.save_capture(out, sem.parse_report(TEXT, URL, 'schedule maker'), TEXT)
            pending = sem.keep_for_sem_pending(pack, market='us')
            self.assertEqual(pending, ['needs query'])

    def test_resume_skips_saved_keyword_after_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'sem';cp=Path(tmp)/'sem-checkpoint.json'
            calls=[]
            def collect(k):
                calls.append(k)
                if k=='other':return dict(kind='stop',stop_kind='quota_exhausted',keyword=k), 'quota'
                return sem.parse_report(TEXT,URL,k),TEXT
            r=sem.run_queue(['schedule maker','other'],out,cp,'us',collect)
            self.assertEqual(r['completed'],1)
            self.assertEqual(json.loads(cp.read_text())['provider'],'sem')
            calls.clear()
            sem.run_queue(['schedule maker','other'],out,cp,'us',collect)
            self.assertEqual(calls,['other'])
            self.assertEqual(len(list(out.glob('runs/*/capture.json'))),3)

    def test_sim_lock_does_not_block_sem_and_same_provider_cannot_run_twice(self):
        with provider_lock('sim'):
            with provider_lock('sem'):pass
            with self.assertRaises(RuntimeError):
                with provider_lock('sim'):pass

    def test_login_stops_before_attempting_search(self):
        tab=Mock();tab.js.return_value=dict(url=URL,text='请重新登录')
        with patch('sem_3ue_ui.require_mirror_tab'),patch('sem_3ue_ui.submit_keyword_overview') as submit:
            payload,raw=sem.collect(tab,'schedule maker')
        submit.assert_not_called()
        self.assertEqual(payload['stop_kind'],'login_required')

    def test_mobile_report_does_not_fill_desktop_metrics(self):
        self.assertEqual(sem.parse_report(TEXT.replace('桌面设备','移动设备'),URL,'schedule maker')['kind'],'unsettled')

    def test_tokens_are_not_persisted_in_urls(self):
        self.assertNotIn('secret',safe_url(URL+'&__gmitm=secret&token=secret'))
        self.assertIn('db=us',safe_url(URL))


if __name__=='__main__':unittest.main()
