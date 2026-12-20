import unittest,tempfile
from research import Research,brier
class Tests(unittest.TestCase):
 def test_archive(self):
  with tempfile.TemporaryDirectory() as d:
   r=Research(d+'/archive.db');r.save('test','x',{'a':1});self.assertEqual(r.summary(),'test: 1 records');r.db.close()
 def test_score(self):
  self.assertAlmostEqual(brier([dict(probability=.8,outcome=1,predicted_at=1,resolved_at=2)]),.04)
 def test_future(self):
  with self.assertRaises(ValueError):brier([dict(probability=.8,outcome=1,predicted_at=3,resolved_at=2)])
if __name__=='__main__':unittest.main()
