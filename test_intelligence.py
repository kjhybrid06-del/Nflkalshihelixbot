import unittest
from intelligence import indicators
class TestIndicators(unittest.TestCase):
 def test_flat(self):
  self.assertEqual(indicators([10]*21)['momentum20'],0)
 def test_short(self):
  with self.assertRaises(ValueError):indicators([1])
