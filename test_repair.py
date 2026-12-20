import unittest
from unittest.mock import patch
import requests
import intelligence
class Repair(unittest.TestCase):
 def test_fallback(self):
  with patch('intelligence.fetch',side_effect=[requests.ConnectionError(),{'events':[]}]) as f:
   self.assertEqual(intelligence.fetch_scoreboard('football/nfl'),{'events':[]})
   self.assertEqual(f.call_count,2)
 def test_invalid(self):
  with patch('intelligence.fetch',return_value={}):
   with self.assertRaises(ValueError):intelligence.fetch_scoreboard('football/nfl')
