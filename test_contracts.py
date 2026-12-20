import unittest
import contracts
class API:
 def call(self,method,path,params):
  assert params['series_ticker']=='KXBTC'
  return {'markets':[{'ticker':'KXBTC-1'},{'ticker':'OTHER-1'}]}
 def market(self,ticker):return {'ticker':ticker,'rules_primary':'Example','status':'active','close_time':'example'}
class TestContracts(unittest.TestCase):
 def test_series(self):self.assertEqual(contracts.series_markets(API(),'KXBTC'),([{'ticker':'KXBTC-1'}],True))
 def test_inspect(self):self.assertIn('No order placed',contracts.inspect(API(),'KXBTC-1'))
 def test_audit(self):self.assertIn('blocked',contracts.audit(API(),'KXBTC-1'))
 def test_invalid(self):
  with self.assertRaises(ValueError):contracts.series_markets(API(),'bad/path')
