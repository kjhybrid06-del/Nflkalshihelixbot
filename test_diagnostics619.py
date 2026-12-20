"""Offline reproduction of signal rejection, expiry, quote and fee paths."""
from contextlib import redirect_stdout
import datetime as dt
from io import StringIO
import json
import time
import unittest
from unittest.mock import patch

import bot
import diagnostics619 as diag
import signals619 as signals
from test_auto import Exchange, SERIES, TICKER


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        block=patch('socket.socket.connect',side_effect=AssertionError('No network'))
        block.start()
        self.addCleanup(block.stop)
        self.transport=Exchange()
        api=bot.Kalshi('','',session=self.transport)
        self.h=bot.Helix(api,bot.Store(':memory:'))
        self.addCleanup(self.h.store.con.close)
        self.scanner=self.h.scanner
        self.h.command('/auto learn')
        self.h.store.con.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?,?)',
            [(str(i),'yes','OLD'+str(i),SERIES,14,0,int(i<99)) for i in range(100)])
        series=patch('autonomous.SERIES',(SERIES,))
        series.start()
        self.addCleanup(series.stop)
        self.out=StringIO()
        mock=redirect_stdout(self.out)
        mock.__enter__()
        self.addCleanup(mock.__exit__,None,None,None)

    def tearDown(self):
        self.assertEqual(self.transport.writes,[])

    def run_scan(self,age=0):
        now=time.time()
        end=int(now)//60*60
        values=dict(signals.indicators({end-i*60:(100,1) for i in range(90)},now),
                    last=100,asof=now,tick_time=now-age)
        with patch.object(signals,'spot',return_value=values):
            self.scanner.scan()
        return self.h.command('/auto')

    def test_observed_fractional_prices(self):
        for raw in ('0.0620','0.0430','0.0340','0.0690'):
            with self.assertRaisesRegex(diag.Rejection,'fractional_cent_yes_ask'):
                bot.quote({'yes_ask_dollars':raw},'yes','buy')
        self.transport.ask=6.2
        self.assertIn('fractional_cent_yes_ask',self.run_scan())
        self.assertIn('quote_c=6.2',self.h.command('/diagnostics'))

    def test_malformed_and_missing(self):
        for raw in ('NaN','inf','-3',None,'secret','0','1.00'):
            with self.assertRaises(diag.Rejection):
                bot.quote({'yes_ask_dollars':raw},'yes','buy')
        self.assertEqual(bot.quote({'yes_ask_dollars':'0.0700'},'yes','buy'),7)

    def test_advanced_called_and_fee_is_distinct(self):
        with patch.object(signals,'estimate',wraps=signals.estimate) as estimator:
            summary=self.run_scan()
            estimator.assert_called_once()
        self.assertIn('advanced attempted=1, scored=1',summary)
        event=json.loads(self.out.getvalue().splitlines()[0])['helix_scan']
        self.assertEqual((event['qty'],event['reserve_each_c'],event['fee_c']),(2,20,3))
        self.assertAlmostEqual(event['net_c'],36.666667)
        self.assertIn('qualified',summary)

    def test_expired_during_evaluation(self):
        self.assertIn('tick_expired_during_book_read',self.run_scan(age=31))
        self.assertIn('tick_expired_during_book_read',self.out.getvalue())
        self.assertIn('advanced attempted=1, scored=1',self.run_scan())
        self.assertIn('sample_added=0',self.h.command('/auto'))
        self.assertNotIn('tick_expired',self.h.command('/auto'))
        self.assertIn('tick_expired',self.h.command('/diagnostics'))

    def test_changed_book(self):
        with patch.object(signals,'book',return_value={'ask':70.1,'depth':5}):
            text=self.run_scan()
        self.assertIn('book_ask_changed',text)
        self.assertIn('ask_c=70.1',text)
        self.assertIn('quote_c=70',text)

    def test_empty_book(self):
        with patch.object(signals,'book',side_effect=diag.Rejection('empty_book')):
            self.assertIn('orderbook / empty_book',self.run_scan())

    def test_invalid_probability(self):
        with patch.object(signals,'lower',return_value=float('nan')):
            self.assertIn('probability / invalid_probability_output',self.run_scan())

    def test_sanitized_exception(self):
        private='https://example.invalid/SECRET_TEST?token=HIDDEN'
        with patch.object(signals,"spot",side_effect=ValueError(private)):
            self.scanner.scan()
            summary=self.h.command("/auto")
        for text in (summary,self.h.command('/diagnostics'),self.out.getvalue(),self.scanner.diag.alerts[0]):
            self.assertIn('ValueError',text)
            self.assertNotIn('SECRET_TEST',text)
            self.assertNotIn('HIDDEN',text)
            self.assertIn(TICKER,text)

    def test_staleness_and_no_cross_market_cache(self):
        self.assertIn(TICKER,self.run_scan())
        with patch.object(self.h.api,'call',return_value={'markets':[]}):
            self.scanner.scan()
        self.assertNotIn(TICKER,self.h.command('/auto'))
        self.assertIn('no_open_market',self.h.command('/auto'))

    def test_rejected_window(self):
        m=self.h.api.market(TICKER)
        m['close_time']=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=70)).isoformat()
        with patch.object(self.h.api,'call',return_value={'markets':[m]}):
            self.assertIn('outside_entry_window',self.run_scan())

    def test_missing_target(self):
        m=self.h.api.market(TICKER)
        del m['floor_strike']
        with patch.object(self.h.api,'call',return_value={'markets':[m]}):
            self.assertIn('contract / missing_target',self.run_scan())

    def test_zero_reserve_effect_on_expected_profit_for_fixed_quantity(self):
        self.scanner.reserve=25
        summary=self.run_scan()
        self.assertIn('reserve_each_c=25',summary)
        self.assertIn('fee_c=3',summary)
        self.assertIn('net_c=36.666667',summary)
