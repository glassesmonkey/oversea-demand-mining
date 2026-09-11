"""Optional real background-CDP DOM regression; no SIM/SEM requests or quotas."""
import os
import sys
import time
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from website_keywords import TABLE_JS, SCROLL_JS


@unittest.skipUnless(os.environ.get('ODM_BROWSER_TEST') == '1', 'requires an existing local CDP browser')
class BackgroundVirtualTableTest(unittest.TestCase):
    def test_scroll_updates_virtual_rows_and_preserves_cell_alignment(self):
        from cdp import Tab
        fixture=Path(__file__).parent/'fixtures/virtual_keywords.html'
        tab=Tab(fixture.resolve().as_uri())
        try:
            tab.enable()
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                state=tab.js(TABLE_JS,timeout=10)
                if state.get('headers'):break
                time.sleep(.1)
            seen={}
            for _ in range(40):
                state=tab.js(TABLE_JS,timeout=10)
                self.assertEqual(state['headers'],['Keyword','Volume'])
                for cells in state['rows']:seen[cells[0]]=cells[1]
                if len(seen)==100:break
                self.assertTrue(tab.js(SCROLL_JS.replace('__POSITION__','c.scrollTop+140'),timeout=10))
                time.sleep(.02)
            self.assertEqual(len(seen),100)
            self.assertEqual(seen['keyword 0'],'3000')
            self.assertEqual(seen['keyword 99'],'3099')
        finally:
            tab.close()


if __name__=='__main__':unittest.main()
