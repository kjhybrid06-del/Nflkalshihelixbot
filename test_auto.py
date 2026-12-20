"""Signed request integration tests. The transport never opens a socket."""
import datetime as dt
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import ed25519
import autonomous
import bot
from test_bot import Response

bot.CUTOFF_OVERRIDE_DAY = None  # tests exercise the normal cutoff

SERIES = 'KXBTC15M'
EVENT = SERIES+'-DEMO'
TICKER = EVENT+'-00'


class Exchange:
    def __init__(self):
        self.writes = []
        self.positions = []
        self.cash = 2000
        self.mark = 0
        self.bid = 68
        self.ask = 70
        self.timeout = False
        self.fills = None

    def request(self, method, url, **kw):
        path = url.split('/v2/')[1]
        if path.startswith('portfolio/'):
            assert kw['headers']['KALSHI-ACCESS-SIGNATURE']
        if method == 'POST':
            assert path == 'portfolio/events/orders'
            body = kw['json']
            self.writes.append(body)
            if self.timeout:
                raise TimeoutError
            return Response(dict(order_id='example',fill_count=self.fills or body['count'],
                                 remaining_count='0.00',client_order_id=body['client_order_id']))
        close = dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=210)
        m = dict(ticker=TICKER,event_ticker=EVENT,status='active',rules_primary='Fixture',
                 close_time=close.isoformat(),yes_ask=self.ask,yes_bid=self.bid,no_ask=100-self.bid)
        m.update(floor_strike=100,strike_type='greater_or_equal')
        if path.endswith('/orderbook'):
            return Response(dict(orderbook_fp=dict(
                yes_dollars=[[str(self.bid/100),'20']],no_dollars=[[str((100-self.ask)/100),'20']])))
        if path.startswith('markets/OLD'):
            return Response(dict(market=dict(ticker=path.split('/')[1],status='finalized',result='yes')))
        return Response({
            'portfolio/balance':dict(balance=self.cash,portfolio_value=self.mark),
            'portfolio/orders':dict(orders=[]),'portfolio/deposits':dict(deposits=[]),
            'portfolio/withdrawals':dict(withdrawals=[]),
            'portfolio/positions':dict(market_positions=self.positions),
            'markets':dict(markets=[m]),'markets/'+TICKER:dict(market=m),
            'series/'+SERIES:dict(series=dict(ticker=SERIES,fee_type='quadratic',fee_multiplier=1))
        }[path])


class AutoTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(bot,'LIVE',True),patch.object(bot,'DB_PATH',':memory:'),
                  patch.object(autonomous,'SERIES',(SERIES,)),patch.object(bot,'FEE_RESERVE_CENTS',20),
                  patch('socket.socket.connect',side_effect=AssertionError('Network forbidden'))):
            p.start()
            self.addCleanup(p.stop)
        self.x = Exchange()
        def fake_spot(series):
            import time
            now=time.time()
            end=int(now)//60*60
            return dict(autonomous.signals.indicators({end-60*i:(100,1) for i in range(90)},now),
                        last=100,asof=now)
        fake=patch.object(autonomous.signals,'spot',side_effect=fake_spot)
        fake.start()
        self.addCleanup(fake.stop)
        api = bot.Kalshi('fixture','',base='https://exchange.invalid/v2',session=self.x)
        api.key = ed25519.Ed25519PrivateKey.generate()
        self.h = bot.Helix(api,bot.Store(':memory:'))
        self.db = self.h.store.con
        self.addCleanup(self.db.close)
        # Isolated legacy crypto fixture. Exercise its old signal and account path.
        # Production validation is exercised separately in test_universe619.
        scanner=self.h.scanner
        scanner.opportunities=scanner.candidates
        scanner.validate_entry=scanner.recheck
        self.scan = scanner.scan

    def enable(self, wins=99):
        self.db.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?,?)',
            [(str(i),'yes','OLD'+str(i),SERIES,14,0,int(i<wins)) for i in range(100)])
        self.h.command('/arm')
        self.h.command('/auto on')

    def holding(self,n=2):
        self.x.positions = [dict(ticker=TICKER,position_fp=str(n),
            market_exposure_dollars=str(.7*n),fees_paid_dollars='0.04')]
        self.x.cash = 1856
        self.x.mark = 140

    def test_signed_entry_and_exit(self):
        self.enable()
        self.scan()
        order, = self.x.writes
        self.assertEqual((order['side'],order['count'],order['price']),('bid','2.00','0.7000'))
        self.assertEqual(self.scan(),[])
        self.holding()
        self.x.bid = 74
        self.assertEqual(self.scan(),[])
        self.x.bid = 76
        self.x.fills = '1.00'
        self.scan()
        sell = self.x.writes[-1]
        self.assertTrue(sell['reduce_only'])
        self.assertEqual((sell['side'],sell['time_in_force']),('ask','immediate_or_cancel'))
        self.holding(1)
        self.x.bid = 78
        self.scan()
        self.assertEqual(self.x.writes[-1]['count'],'1.00')

    def test_observe_and_resolve(self):
        self.h.command('/auto learn')
        self.scan()
        self.scan()
        self.assertEqual(self.db.execute('SELECT count(*) FROM samples').fetchone()[0],2)
        self.db.execute("UPDATE samples SET ticker='OLD1',due=0")
        self.scan()
        self.assertEqual(dict(self.db.execute('SELECT side,win FROM samples')),{'yes':1,'no':0})
        self.assertFalse(self.x.writes)

    def test_low_bound(self):
        self.enable(85)
        self.assertEqual(self.scan(),[])
        self.assertFalse(self.x.writes)

    def test_cold_start_and_stop(self):
        with self.assertRaises(RuntimeError):
            self.h.command('/auto on')
        self.h.command('/arm')
        self.h.command('/auto on')
        self.scan()
        self.h.command('/stop')
        self.h.command('/arm')
        self.assertEqual(self.h.scanner.mode,'off')
        self.assertFalse(self.x.writes)

    def test_daily_halt_persists_after_recovery(self):
        self.enable()
        self.x.cash = 1500
        self.scan()
        self.x.cash = 2000
        self.scan()
        self.assertFalse(self.x.writes)

    def test_exposure(self):
        self.x.cash = 700
        self.enable()
        self.scan()
        self.assertFalse(self.x.writes)

    def test_timeout(self):
        self.enable()
        self.x.timeout = True
        self.assertIn('UNKNOWN',self.scan()[0])
        self.scan()
        self.assertEqual(len(self.x.writes),1)
        self.assertEqual(self.h.store.unknown(),1)

    def test_manual_holdings_untouched(self):
        self.enable()
        self.holding()
        self.x.bid = 90
        self.scan()
        self.assertFalse(self.x.writes)

    def test_daily_remaining_budget_accounts_for_holdings(self):
        self.enable()
        self.x.cash = 1640
        self.x.mark = 100
        self.assertEqual(self.h.account()['daily_room'],140)
        self.scan()
        self.assertFalse(self.x.writes)

    def test_no_side_entry(self):
        self.enable()
        self.db.execute("UPDATE samples SET side='no',bucket=6")
        self.scan()
        order, = self.x.writes
        self.assertEqual((order['side'],order['price'],order['count']),('ask','0.6800','3.00'))

    def test_no_retry_after_zero_fill(self):
        self.enable()
        self.x.fills = '0.00'
        self.scan()
        self.db.execute("DELETE FROM samples WHERE event=?",(EVENT,))
        self.scan()
        self.assertEqual(len(self.x.writes),1)

    def test_unsupported_fees(self):
        self.enable()
        with patch.object(autonomous,'fees_supported',return_value=False):
            self.scan()
        self.assertFalse(self.x.writes)

    def test_startup_without_routine_pause(self):
        self.assertIn('LIVE AUTO ON',self.h.startup())
        self.assertFalse(self.h.watches_enabled)
        self.assertTrue(self.h.store.get('armed'))
        self.assertEqual(self.h.scanner.mode,'on')
        self.assertFalse(self.x.writes)

    def test_emergency_stop_persists(self):
        self.h.startup()
        self.h.command('/stop')
        again=bot.Helix(self.h.api,self.h.store)
        self.assertIn('STOPPED',again.startup())
        self.assertFalse(again.store.get('armed'))
        self.assertEqual(again.scanner.scan(),[])
        again.command('/arm')
        again.command('/auto on')
        self.assertIn('LIVE AUTO ON',again.startup())

    def test_disabled_and_explicit_learning(self):
        with patch.object(bot,'LIVE',False):
            self.h.startup()
            self.assertEqual(self.h.scanner.mode,'learn')
            self.assertFalse(self.h.store.get('armed'))
        self.h.command('/auto learn')
        self.h.startup()
        self.assertEqual(self.h.scanner.mode,'learn')

    def test_unknown_submission_blocks_restart(self):
        self.enable()
        self.x.timeout=True
        self.scan()
        self.assertIn('STOPPED',self.h.startup())
        self.assertFalse(self.h.store.get('armed'))
        self.assertEqual(len(self.x.writes),1)

    def test_insufficient_depth(self):
        self.enable()
        with patch.object(autonomous.signals,'book',return_value={'ask':70,'depth':.25}):
            self.scan()
        self.assertFalse(self.x.writes)

    def test_signal_recheck_prevents_stale_submission(self):
        self.enable()
        good=dict(ask=70,depth=50,spread=2)
        with patch.object(autonomous.signals,'book',side_effect=[good,dict(good,ask=71)]):
            with self.assertRaises(ValueError):
                self.scan()
        self.assertFalse(self.x.writes)

    def test_new_entry_uses_account_limits_after_settlement(self):
        self.enable()
        self.scan()
        self.assertEqual(len(self.x.writes),1)
        self.x.cash=2050
        with patch(__name__+'.EVENT',SERIES+'-NEXT'),patch(__name__+'.TICKER',SERIES+'-NEXT-00'):
            self.scan()
        self.assertEqual(len(self.x.writes),2)
        self.assertNotEqual(self.x.writes[0]['ticker'],self.x.writes[1]['ticker'])
        self.assertEqual(self.x.writes[1]['count'],'2.00')


class OverrideTests(unittest.TestCase):
    def test_override_is_date_scoped(self):
        with patch.object(bot,'today',return_value='2026-12-20'),patch.object(bot,'CUTOFF_OVERRIDE_DAY','2026-12-20'):
            self.assertTrue(bot.cutoff_overridden())
        with patch.object(bot,'today',return_value='2026-12-21'),patch.object(bot,'CUTOFF_OVERRIDE_DAY','2026-12-20'):
            self.assertFalse(bot.cutoff_overridden())
