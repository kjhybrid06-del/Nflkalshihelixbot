import unittest
from unittest.mock import patch
import signals619 as signals
import backtest


class Indicators(unittest.TestCase):
    def setUp(self):
        self.bars={t*60:(100.,1.) for t in range(100)}
        self.flat=signals.indicators(self.bars,5400)

    def test_flat(self):
        self.assertEqual(self.flat['rsi'],50)
        self.assertEqual(self.flat['macd'],0)
        self.assertEqual(self.flat['momentum'],[0,0,0])
        self.assertEqual(self.flat['volume30'],30)
        self.assertEqual(self.flat['sigma'],0)

    def test_missing_or_invalid(self):
        for bad in (None,(0,10),(100,-1),(float('nan'),1)):
            self.bars[5340]=bad
            with self.assertRaises(ValueError):
                signals.indicators(self.bars,5400)

    def test_no_future_price_leakage(self):
        self.bars[5460]=(9999,99)
        self.assertEqual(self.flat,signals.indicators(self.bars,5459))
        updated=signals.indicators(self.bars,5460)
        self.assertEqual(updated['rsi'],100)
        self.assertGreater(updated['macd'],updated['signal'])

    def test_trading_gate(self):
        def check(w,n,price=70,spread=2):
            return signals.estimate(self.flat,100,180,'yes',w,n,price,spread,2)
        self.assertFalse(check(99,99)['allowed'])
        self.assertFalse(check(85,100)['allowed'])
        self.assertFalse(check(99,100,95)['allowed'])
        self.assertFalse(check(99,100,70,55)['allowed'])
        ok=check(99,100)
        self.assertTrue(ok['allowed'])
        self.assertEqual(ok['fees'],3)
        self.assertEqual(ok['slippage'],2)
        self.assertAlmostEqual(ok['net'],200*ok['probability']-145)

    def test_spot_changes_prediction(self):
        def prob(p):
            return signals.estimate(dict(self.flat,last=p),100,180,'yes',99,100,70,2,2)['probability']
        self.assertLess(prob(99),prob(101))

    def test_stale_spot_rejected(self):
        class Reply:
            def raise_for_status(self):pass
            def json(self):return self.data
        candles,ticker=Reply(),Reply()
        candles.data=[[t-60,0,0,0,p,v] for t,(p,v) in self.bars.items()]
        ticker.data={'time':'1970-01-01T00:00:00Z','price':'100'}
        with patch('signals619.time.time',return_value=5400),patch('signals619.requests.get',side_effect=[candles,ticker]):
            with self.assertRaisesRegex(ValueError,'Stale'):
                signals.spot('KXBTC15M')

    def test_advanced_replay_without_future_bars(self):
        from test_history import row
        rows=[row(i) for i in range(101)]
        last=rows[-1]
        t=(last[2]-300)//60*60
        bars={t-i*60:(100,1) for i in range(90)}
        inputs=({last[1]:100},{'BTC':bars})
        before=backtest.replay(rows,inputs=inputs)
        self.assertEqual(before['trade_count'],1)
        self.assertEqual(before['net_cents'],8)
        bars[t+60]=(1000,1)
        self.assertEqual(before,backtest.replay(rows,inputs=inputs))
