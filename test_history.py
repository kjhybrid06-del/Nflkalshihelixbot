import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backtest
import bot
import history
import refresh


def iso(t):
    return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()


def row(i=0, result='yes', series='KXBTC15M'):
    event=f'{series}-{i}'
    close=10_000_000+900*i
    return [event,event+'-00',close,close+3.25,result,
            [[close-300,7000,6900],[close-60,7900,7800]]]


def market(r):
    return dict(ticker=r[1],event_ticker=r[0],open_time=iso(r[2]-900),
                close_time=iso(r[2]),settlement_ts=iso(r[3]),result=r[4])


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'seed.gz'
        self.h=bot.Helix(store=bot.Store(':memory:'))
        self.db=self.h.store.con
        self.addCleanup(self.db.close)
        self.end=row(2)[2]

    def test_merge_twice_preserves_observed_bucket_and_database(self):
        r=row()
        self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,NULL)',
                        (r[0],'yes',r[1],'KXBTC15M',11,1))
        self.h.store.put('stake','2.00')
        refresh.save(self.path,self.end,[r,row(1)])
        for _ in range(2):
            history.seed(self.db,self.path,self.end)
        self.assertEqual(self.db.execute('SELECT count(*),sum(win) FROM samples').fetchone(),(4,2))
        self.assertEqual(self.db.execute("SELECT bucket FROM samples WHERE ticker=? AND side='yes'",
                                        (r[1],)).fetchone(),(11,))
        self.assertEqual(self.h.store.get('stake'),'2.00')
        self.assertIn('4 settled sides',self.h.command('/auto'))

    def test_future_and_expired_results_excluded(self):
        refresh.save(self.path,self.end,[row(),row(1)])
        history.seed(self.db,self.path,row()[2])
        history.seed(self.db,self.path,self.end+90*history.DAY)
        self.assertEqual(self.db.execute('SELECT count(*) FROM samples').fetchone()[0],0)

    def test_quote_timing_and_subcent(self):
        r=row()
        close=r[2]
        bars=[dict(end_period_ts=close-offset,yes_ask={'close_dollars':a},
                   yes_bid={'close':'.6400'}) for offset,a in
              [(0,'.99'),(60,'.98'),(120,'.7000'),(300,'.6550'),(360,'.65')]]
        actual=history.normalize(market(r),bars)
        self.assertEqual(list(history.observations(actual)),
                         [(close-120,'yes',70),(close-300,'no',36)])
        self.assertNotIn(close,[c[0] for c in actual[-1]])

    def test_conflicting_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            refresh.save(self.path,self.end,[row(),row(result='no')])

    def test_missing_quote_never_imputed(self):
        self.assertEqual(list(history.observations(history.normalize(market(row()),[]))),[])

    def test_walk_forward_uses_only_strictly_earlier_results(self):
        rows=[row(i) for i in range(101)]
        rows[0][3]=rows[-1][2]-300
        self.assertEqual(backtest.replay(rows)['trades'],[])
        rows[0][3]-=.01
        trade,=backtest.replay(rows[::-1])['trades']
        self.assertEqual(trade['n'],100)
        self.assertEqual(trade['ticker'],rows[-1][1])
        self.assertEqual(trade['fees_cents'],6)
        self.assertEqual(trade['net_cents'],10)
        rows[-1][4]='no'
        hold,=backtest.replay(rows,False)['trades']
        self.assertEqual(hold['net_cents'],-143)
        self.assertEqual(hold['lower_bound'],trade['lower_bound'])

    def test_fee_rounding_per_order(self):
        self.assertEqual(backtest.fee(2,70),3)
        self.assertEqual(backtest.fee(1,99),1)
        self.assertEqual(backtest.fee(2,50),4)

    def test_serial_cap_and_daily_stop(self):
        rows=[row(i,'yes' if i<100 else 'no') for i in range(110)]
        self.assertEqual(backtest.replay(rows,False,bankroll=500)['trades'],[])
        result=backtest.replay(rows,False)
        self.assertEqual(len(result['trades']),3)
        self.assertGreaterEqual(result['net_cents'],-500)

    def test_pagination_overlap_and_archive_fallback(self):
        class Fake:
            def get(self,path,**kw):
                if path.startswith('series/fee_changes'):
                    return dict(series_fee_change_arr=[])
                if path.startswith('series/'):
                    return dict(series=dict(ticker=path.split('/')[1],fee_type='quadratic',fee_multiplier=1))
                if path in ('markets','historical/markets'):
                    if kw.get('cursor'):
                        return dict(markets=[])
                    return dict(markets=[market(row(series=kw['series_ticker']))],cursor='next')
                if path=='markets/candlesticks':
                    return dict(markets=[])
                return dict(ticker=path.split('/')[2],candlesticks=[
                    dict(end_period_ts=row()[2]-300,yes_bid=dict(close='.69'),yes_ask=dict(close='.70'))])
        with patch('refresh.time.time',return_value=self.end),patch('refresh.time.sleep'):
            refresh.download(Fake(),self.path,lambda msg:None,self.path)
        meta,rows=history.read(self.path)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0][-1][0][1:], [7000,6900])

    def test_progress_and_startup(self):
        refresh.save(self.path,self.end,[row()])
        with patch.object(history,'SNAPSHOT',self.path),patch('threading.Thread.start'),patch('time.time',return_value=self.end):
            refresh.start(self.h.scanner,self.path.with_name('bot.db'))
        self.assertFalse(self.h.store.get('armed'))
        self.assertIn('1/1 contracts',self.h.command('/auto'))
        self.assertIn('Auto learn',self.h.command('/auto'))

    def test_future_live_result_stays_pending(self):
        r=row()
        self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,NULL)',
                        (r[0],'yes',r[1],'KXBTC15M',14,0))
        reply=dict(market(r),status='finalized')
        with patch.object(self.h.api,'market',return_value=reply),patch('time.time',return_value=r[2]):
            self.h.scanner.settle()
        self.assertIsNone(self.db.execute('SELECT win FROM samples').fetchone()[0])

    def test_batched_markets_with_sparse_times(self):
        groups=list(refresh.batches([market(row(i)) for i in range(90)]))
        self.assertEqual(sum(map(len,groups)),90)
        for g in groups:
            seconds=history.timestamp(g[-1]['close_time'])-history.timestamp(g[0]['close_time'])
            self.assertLessEqual((seconds/60+6)*len(g),10000)

    def test_group_independence(self):
        rows=[row(i) for i in range(100)]+[row(100,series='KXETH15M')]
        self.assertEqual(backtest.replay(rows)['counts']['sample_ready'],0)

    def test_duplicate_candles_and_after_close(self):
        r=row()
        c=dict(end_period_ts=r[2]-300,yes_ask={'close':'.50'},yes_bid={'close':'.48'})
        self.assertEqual(len(history.normalize(market(r),[c,c])[-1]),1)
        with self.assertRaises(ValueError):
            history.normalize(market(r),[c,dict(c,yes_ask={'close':'.51'})])
        self.assertEqual(history.normalize(market(r),[dict(c,end_period_ts=r[2]+30)])[-1],[])

    def test_existing_live_tick_settles_without_a_matching_minute_close(self):
        r=row()
        r[-1]=[[r[2]-300,7010,6990]]
        refresh.save(self.path,self.end,[r])
        self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,NULL)',
                        (r[0],'no',r[1],'KXBTC15M',6,0))
        history.seed(self.db,self.path,self.end)
        self.assertEqual(self.db.execute('SELECT side,bucket,win FROM samples').fetchall(),[('no',6,0)])
