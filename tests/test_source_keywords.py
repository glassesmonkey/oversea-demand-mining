#!/usr/bin/env python3
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import source_keywords as sk
from research_io import save_capture


def source(root, host, words, sim_volume=None):
    folder=root/host;folder.mkdir(parents=True)
    data=dict(host=host,kind='captured',source_host='sim.3ue.co',
              final_url=f'https://sim.3ue.co/#/digitalsuite/websiteanalysis/search-overview/*/999/1m?key={host}',
              keywords=[dict(keyword=w,site_search_clicks_window=9000,sim_volume=sim_volume,
                             organic_share_percent=0,paid_share_percent=100,extra_column='retained') for w in words])
    path=folder/'capture.json';path.write_text(json.dumps(data));return path


def review(word, rows, model='saas'):
    return dict(keyword=word,decision='send_sem',reason='用户要自助生成可打印结果',
                source_record_ids=[r['source_record_id'] for r in rows if r['keyword']==word],
                audience='event organizer',task='generate a schedule',output='printable file',
                landing_type='tool',model=model)


class SourceKeywordsTest(unittest.TestCase):
    def test_saas_boundary_and_no_low_volume_exception(self):
        for v,expected in [(2999,'below_global_volume_min'),(3000,'eligible_for_serp'),('3K','eligible_for_serp'),(3001,'eligible_for_serp'),(0,'below_global_volume_min'),(None,'needs_volume_evidence'),('-', 'needs_volume_evidence')]:
            self.assertEqual(sk.volume_status(v,'saas','high CPC'),expected)
        self.assertEqual(sk.volume_status(2999,'paid_tool','valuable'),'below_global_volume_min')
        self.assertEqual(sk.volume_status(3000,'paid_tool'),'eligible_for_serp')
        self.assertEqual(sk.volume_status(2999,'ads'),'below_ads_priority')
        self.assertEqual(sk.volume_status(3000,'ads'),'eligible_for_serp')

    def test_navigation_and_brand_tasks_differ(self):
        self.assertEqual(sk.classify_keyword('canva login','a.com')['coarse_decision'],'reject')
        for word in ('canva alternative','etsy bulk export','blueprint maker','6aapi'):
            self.assertEqual(sk.classify_keyword(word,'blueprint.io')['coarse_decision'],'hold')
        self.assertEqual(sk.classify_keyword('instagram video downloader','a.com')['coarse_decision'],'reject')

    def test_paid_only_is_retained_as_a_source(self):
        r=sk.classify_keyword('schedule maker','a.com',organic_share_percent=0,paid_share_percent=100)
        self.assertEqual(r['source_channel'],'paid_only')
        self.assertEqual(r['coarse_decision'],'hold')

    def test_unknown_words_need_task_review_not_sim(self):
        r=sk.classify_keyword('schedule maker','a.com',sim_volume=999999)
        self.assertFalse(r['keep_for_sem'])
        self.assertEqual(r['reason'],'needs_task_review')

    def test_cli_replay_deduplicates_queries_and_gates_on_sim_volume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);captures=root/'captures';out=root/'screen'
            a=source(captures,'one.com',['schedule maker','canva login'])
            b=source(captures,'two.com',['Schedule Maker'])
            rows=sk.rows_from_capture(a)+sk.rows_from_capture(b)
            rv=root/'reviews.jsonl';rv.write_text(json.dumps(review('schedule maker',rows))+'\n')
            with redirect_stdout(io.StringIO()):
                sk.main(['--captures-dir',str(captures),'--reviews',str(rv),'--out',str(out)])
            self.assertEqual((out/'keep-for-sim.txt').read_text(),'schedule maker\n')
            self.assertEqual((out/'keep-for-sem.txt').read_text(),'')
            saved=[json.loads(x) for x in (out/'source-keywords.jsonl').read_text().splitlines()]
            self.assertEqual(len(saved),3)
            self.assertEqual(saved[0]['raw_record']['extra_column'],'retained')
            ledger=[json.loads(x) for x in (out/'keyword-ledger.jsonl').read_text().splitlines()]
            self.assertEqual(len(ledger[0]['sources']),2)
            self.assertEqual(len((out/'backfill-hosts.jsonl').read_text().splitlines()),2)
            sim=root/'sim';sim.mkdir()
            (sim/'schedule_maker.json').write_text(json.dumps(dict(keyword='schedule maker',volume='4K',clicks='1.2K',zero_click='55%',sw_kd=22,cpc_range='$0.5 - $3.6',top_urls=['a.com/x'])))
            with redirect_stdout(io.StringIO()):
                sk.main(['--captures-dir',str(captures),'--reviews',str(rv),'--sim-dir',str(sim),'--out',str(out)])
            self.assertEqual((out/'keep-for-sim.txt').read_text(),'')
            self.assertEqual((out/'keep-for-sem.txt').read_text(),'schedule maker\n')
            self.assertEqual((out/'keep-for-serp.txt').read_text(),'schedule maker\n')
            sem=root/'sem'
            save_capture(sem,dict(keyword='schedule maker',kind='captured',market='us',report_bound=True,
                         source_host='sem.3ue.co',final_url='https://sem.3ue.co/analytics/keywordoverview/?q=schedule+maker&db=us',
                         sem_global_volume=150,sem_country_volume=40,sem_kd=12,device='Desktop'),'real report fixture')
            with redirect_stdout(io.StringIO()):
                sk.main(['--captures-dir',str(captures),'--reviews',str(rv),'--sim-dir',str(sim),'--sem-dir',str(sem),'--out',str(out)])
            self.assertEqual((out/'keep-for-sem.txt').read_text(),'')
            self.assertEqual((out/'keep-for-serp.txt').read_text(),'schedule maker\n')
            sheet=list(csv.DictReader(io.StringIO((out/'keep-for-serp.csv').read_text().lstrip('\ufeff'))))
            self.assertEqual(len(sheet),1)
            self.assertEqual(sheet[0]['keyword'],'schedule maker')
            self.assertEqual(sheet[0]['sim_volume'],'4000.0')
            self.assertEqual(sheet[0]['sw_kd'],'22')
            self.assertEqual(sheet[0]['sim_clicks'],'1.2K')
            self.assertEqual(sheet[0]['sem_intent'],'')
            self.assertEqual(len(list((out/'runs').iterdir())),3)

    def test_website_keywords_row_with_sim_volume_skips_overview_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);captures=root/'captures';out=root/'screen'
            folder=captures/'table.com';folder.mkdir(parents=True)
            data=dict(host='table.com',kind='captured',source_host='sim.3ue.co',
                      report_type='website_keywords',completeness='partial',
                      final_url='https://sim.3ue.co/#/organicsearch/pageAnalysis/website-keyword-v2/?key=table.com',
                      keywords=[dict(keyword='schedule maker',sim_volume=4000,sim_kd=22,
                                     site_search_clicks_window=120,organic_share_percent=100,paid_share_percent=0)])
            (folder/'capture.json').write_text(json.dumps(data))
            rows=sk.rows_from_capture(folder/'capture.json')
            rv=root/'reviews.jsonl';rv.write_text(json.dumps(review('schedule maker',rows))+'\n')
            with redirect_stdout(io.StringIO()):
                sk.main(['--captures-dir',str(captures),'--reviews',str(rv),'--out',str(out)])
            self.assertEqual((out/'keep-for-sim.txt').read_text(),'')
            self.assertEqual((out/'keep-for-serp.txt').read_text(),'schedule maker\n')
            ledger=[json.loads(x) for x in (out/'keyword-ledger.jsonl').read_text().splitlines()]
            self.assertEqual(ledger[0]['sim_volume'],4000.0)
            self.assertEqual(ledger[0]['volume_status'],'eligible_for_serp')

    def test_global_gate_uses_sim_scale_not_sem_or_site_clicks(self):
        r=dict(keyword='schedule maker',host='a.com',source_record_id='a',source_valid=True,
               completeness='partial',capture_path='capture',site_search_clicks_window=9000)
        rv=review('schedule maker',[r])
        metrics={'schedule maker':dict(kind='captured',report_bound=True,sem_global_volume=9000,sem_country_volume=9000)}
        led=sk.build_ledger([r],{'schedule maker':rv},metrics)
        self.assertFalse(led[0]['keep_for_serp'])
        self.assertTrue(led[0]['keep_for_sim'])
        self.assertEqual(led[0]['volume_status'],'needs_volume_evidence')
        r['sim_volume']=150
        led=sk.build_ledger([r],{'schedule maker':rv},metrics)
        self.assertEqual(led[0]['volume_status'],'below_global_volume_min')
        self.assertFalse(led[0]['keep_for_sem'])
        self.assertFalse(led[0]['keep_for_serp'])
        r['sim_volume']=3000
        led=sk.build_ledger([r],{'schedule maker':rv},metrics)
        self.assertEqual(led[0]['volume_status'],'eligible_for_serp')
        self.assertTrue(led[0]['keep_for_serp'])
        self.assertEqual(led[0]['sim_volume'],3000.0)

    def test_overview_scale_beats_conflicting_table_cells(self):
        r=dict(keyword='schedule maker',host='a.com',source_record_id='a',source_valid=True,
               completeness='partial',capture_path='capture',sim_volume=120)
        rv=review('schedule maker',[r])
        led=sk.build_ledger([r],{'schedule maker':rv},{}, {'schedule maker':dict(keyword='schedule maker',volume='3.4K')})
        self.assertEqual(led[0]['sim_volume'],3400.0)
        self.assertTrue(led[0]['keep_for_sem'])
        self.assertTrue(led[0]['keep_for_serp'])

    def test_review_sheet_is_one_row_per_gated_keyword(self):
        r=dict(keyword='schedule maker',host='a.com',source_record_id='a',source_valid=True,
               completeness='partial',capture_path='capture',sim_volume=120,
               site_search_clicks_window=90)
        rv=review('schedule maker',[r])
        overview={'keyword':'schedule maker','volume':'5K','clicks':'2K','zero_click':'40%',
                  'sw_kd':18,'sw_kd_label':'Easy','cpc_range':'$1 - $2','top_sites':['ex.com']}
        sem={'kind':'captured','report_bound':True,'intent':'商务','sem_kd':40,
             'sem_global_volume':800,'cpc':1.2,'serp_review_status':'pending',
             'serp_links':[{'url':'https://ex.com/tool','text':'tool'}],
             'capture_path':'/tmp/sem.json'}
        led=sk.build_ledger([r],{'schedule maker':rv},{'schedule maker':sem}, {'schedule maker':overview})
        text=sk.review_sheet_csv(led)
        rows=list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['sim_volume'],'5000.0')
        self.assertEqual(rows[0]['sw_kd'],'18')
        self.assertEqual(rows[0]['sem_intent'],'商务')
        self.assertEqual(rows[0]['sem_serp_urls'],'https://ex.com/tool')
        self.assertEqual(rows[0]['sem_kd'],'40')
        self.assertEqual(rows[0]['source_clicks'],'a.com:90')
        self.assertEqual(rows[0]['keep_for_sem'],'false')

    def test_review_requires_real_task_and_matching_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=source(root/'captures','a.com',['schedule maker'])
            rows=sk.rows_from_capture(path);rv=review('schedule maker',rows);file=root/'reviews.jsonl'
            rv['task']='';file.write_text(json.dumps(rv))
            with self.assertRaises(ValueError):sk.load_reviews(file,rows)
            rv['task']='generate';rv['source_record_ids']=['wrong'];file.write_text(json.dumps(rv))
            with self.assertRaises(ValueError):sk.load_reviews(file,rows)

    def test_legacy_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'summary.json').write_text('{"sim_volume_min":3000}')
            with self.assertRaises(ValueError):sk.write_outputs(root,[],[])
            self.assertEqual(json.loads((root/'summary.json').read_text()),{'sim_volume_min':3000})

    def test_findword_snapshot_rejects_sem_volume_without_sim_scale(self):
        r=dict(keyword='schedule maker',host='a.com',source_record_id='a',source_valid=True,
               completeness='partial',capture_path='capture',site_search_clicks_window=9000)
        rv=review('schedule maker',[r])
        metrics={'schedule maker':dict(kind='captured',report_bound=True,sem_global_volume=9000)}
        led=sk.build_ledger([r],{'schedule maker':rv},metrics)
        result=sk.inspect_findword_snapshot(led, sk.review_sheet_csv(led))
        self.assertFalse(result['complete'])
        self.assertTrue(any('lacks SIM 规模' in e or 'without SIM 规模' in e for e in result['errors']))
        self.assertFalse(led[0]['keep_for_serp'])

    def test_findword_snapshot_rejects_csv_row_below_3000(self):
        csv_text='keyword,sim_volume\ncheap tool,2999\n'
        result=sk.inspect_findword_snapshot([], csv_text)
        self.assertFalse(result['complete'])
        self.assertTrue(any('2999' in e and '< 3000' in e for e in result['errors']))

    def test_verify_findword_cli_is_fail_closed(self):
        import verify_findword
        with tempfile.TemporaryDirectory() as tmp:
            screen=Path(tmp)
            (screen/'keyword-ledger.jsonl').write_text(json.dumps({
                'keyword':'schedule maker','coarse_decision':'send_sem','keep_for_serp':True,
                'sim_volume':None,'volume_status':'needs_volume_evidence',
                'metrics':{'sem_global_volume':9000}}) + '\n')
            (screen/'keep-for-serp.csv').write_text('keyword,sim_volume\nschedule maker,9000\n')
            with redirect_stdout(io.StringIO()) as buf:
                code=verify_findword.main(['--screen',str(screen)])
            self.assertEqual(code,1)
            payload=json.loads(buf.getvalue())
            self.assertFalse(payload['complete'])
            self.assertTrue(payload['errors'])

    def test_findword_snapshot_passes_sim_scale_3000(self):
        r=dict(keyword='schedule maker',host='a.com',source_record_id='a',source_valid=True,
               completeness='partial',capture_path='capture',sim_volume=3000)
        rv=review('schedule maker',[r])
        led=sk.build_ledger([r],{'schedule maker':rv},{})
        result=sk.inspect_findword_snapshot(led, sk.review_sheet_csv(led))
        self.assertTrue(led[0]['keep_for_serp'])
        self.assertEqual(result['errors'],[])
        self.assertTrue(result['complete'])

    def test_cross_domain_capture_cannot_supply_sem_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=source(Path(tmp),'a.com',['schedule maker'])
            d=json.loads(path.read_text());d['final_url']=d['final_url'].replace('key=a.com','key=b.com');path.write_text(json.dumps(d))
            rows=sk.rows_from_capture(path)
            result=sk.build_ledger(rows,{'schedule maker':review('schedule maker',rows)}, {})[0]
            self.assertFalse(result['keep_for_sem'])
            self.assertEqual(result['reason'],'source_unbound_or_stopped')


if __name__=='__main__':unittest.main()
