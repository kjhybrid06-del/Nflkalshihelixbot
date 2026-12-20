"""Offline repeated-quote integration tests using the repository's signed simulator."""
import unittest
from unittest.mock import patch
import test_auto as fixtures
import autonomous
import bot


class RepeatTests(unittest.TestCase):
    setUp = fixtures.AutoTests.setUp
    enable = fixtures.AutoTests.enable
    holding = fixtures.AutoTests.holding

    def test_btc_eth_both_sides_score_again(self):
        self.h.command('/auto learn')
        api=self.h.api
        market=api.market(fixtures.TICKER)
        series=('KXBTC15M','KXETH15M')
        for s in series:
            for side,bucket in [('yes',14),('no',6)]:
                self.db.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?,?)',
                    [(s+str(i),side,'OLD'+str(i),s,bucket,0,int(i<85)) for i in range(100)])
        original=api.call
        def read(method,path,params=None,**kwargs):
            self.assertEqual(method,'GET')
            if path=='markets':
                event=params['series_ticker']+'-DEMO'
                return {'markets':[dict(market,event_ticker=event,ticker=event+'-00')]}
            return original(method,path,params=params,**kwargs)
        with patch.object(autonomous,'SERIES',series),patch.object(api,'call',side_effect=read),patch.object(
                autonomous.signals,'estimate',wraps=autonomous.signals.estimate) as score:
            for i in range(3):
                self.scan()
                self.assertEqual((self.h.scanner.attempts,self.h.scanner.scored),(4,4))
                self.assertEqual(score.call_count,4*(i+1))
                self.assertEqual(self.db.execute('SELECT count(*) FROM samples WHERE win IS NULL').fetchone()[0],4)
        self.assertFalse(self.x.writes)

    def test_reprice_then_entry_and_exit(self):
        self.enable()
        self.x.ask=76
        self.scan()
        self.assertIn('sample_below_100',self.h.command('/auto'))
        self.assertFalse(self.x.writes)
        self.x.ask=70
        self.scan()
        self.assertEqual(self.h.scanner.scored,1)
        self.assertIn('fee_c=3',self.h.command('/auto'))
        self.assertEqual(self.db.execute("SELECT bucket FROM samples WHERE event=? AND side='yes'",
                                         (fixtures.EVENT,)).fetchone(),(15,))
        self.assertEqual(self.x.writes[0]['count'],'2.00')
        for _ in range(3):
            self.scan()
            self.assertIn('prior_submission',self.h.command('/auto'))
        self.holding()
        self.x.bid=74
        self.x.ask=75
        self.scan()
        self.assertEqual(len(self.x.writes),1)
        self.x.bid=76
        self.x.ask=77
        self.scan()
        self.assertTrue(self.x.writes[-1]['reduce_only'])
        self.scan()
        self.x.positions=[]
        self.x.ask,self.x.bid=70,68
        self.scan()
        self.assertEqual([o['side'] for o in self.x.writes],['bid','ask'])

    def test_transient_failure_recovery_and_stop(self):
        self.enable()
        with patch.object(autonomous.signals,'spot',side_effect=ValueError('temporary')):
            self.scan()
        self.assertEqual((self.h.scanner.attempts,self.h.scanner.scored),(1,0))
        self.assertFalse(self.x.writes)
        self.x.ask=71
        self.scan()
        self.assertEqual(self.x.writes[0]['price'],'0.7100')
        self.assertEqual(self.db.execute('SELECT count(*) FROM samples WHERE win IS NULL').fetchone()[0],2)
        self.h.command('/stop')
        self.scan()
        self.assertEqual(len(self.x.writes),1)

    def test_repeat_preserves_daily_lock(self):
        self.enable()
        for balance in (1500,2000,2100):
            self.x.cash=balance
            self.scan()
            self.assertEqual(self.h.scanner.scored,1)
            self.assertIn('daily_limit',self.h.command('/auto'))
        self.assertFalse(self.x.writes)

    def test_repeat_preserves_exposure_cap(self):
        self.x.cash=700
        self.enable()
        for _ in range(3):
            self.scan()
            self.assertEqual(self.h.scanner.scored,1)
            self.assertIn('exposure_limit',self.h.command('/auto'))
        self.assertFalse(self.x.writes)

    def test_settled_side_never_reevaluated(self):
        self.enable()
        self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,?)',
                        (fixtures.EVENT,'yes',fixtures.TICKER,fixtures.SERIES,14,0,1))
        self.scan()
        self.assertIn('settled_or_conflicting_event',self.h.command('/auto'))
        self.assertFalse(self.x.writes)
