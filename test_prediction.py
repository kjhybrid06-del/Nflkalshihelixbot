import unittest
from prediction import evaluate,lower
class TestPrediction(unittest.TestCase):
 def test_gate(self):
  self.assertLess(lower(85,100),.85)
  self.assertGreater(lower(100,100),.85)
 def test_flat(self):
  r=evaluate([100.]*600,99)
  self.assertTrue(r['passes_research_gate'])
  self.assertEqual(r['side'],'yes')
 def test_invalid(self):
  with self.assertRaises(ValueError):evaluate([100.]*10,99)
