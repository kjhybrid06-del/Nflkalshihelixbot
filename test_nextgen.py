import unittest,tempfile
from pathlib import Path
import nextgen
class Response:
    content=b'season,week,player_display_name,avg_separation\n2025,1,Test Player,3.2\n2025,0,Test Player,4.0\n'
    def raise_for_status(self):pass
class Session:
    def get(self,*a,**kw):return Response()
class Tests(unittest.TestCase):
    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertEqual(nextgen.refresh(root,Session())['receiving'],'2 rows')
            self.assertIn('avg_separation=3.2',nextgen.player('Test Player',root))
            self.assertNotIn('W0',nextgen.player('Test Player',root))
            self.assertIn('cache age',nextgen.status(root))
            class Bad:
                def get(self,*a,**kw):raise OSError()
            self.assertIn('FAILED',nextgen.refresh(root,Bad())['receiving'])
            self.assertIn('3.2',nextgen.player('Test Player',root))
