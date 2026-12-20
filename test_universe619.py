"""Network-disabled tests of the real discovery, evidence and execution wiring."""
import datetime as dt
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import ed25519
import bot
import evidence619 as ev
import market_models as models
import universe619
from test_bot import Response


def iso(t):
    return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()


def series(t,category='Financials'):
    return dict(ticker=t,title=t,category=category,fee_multiplier=1,fee_type='quadratic',
                settlement_sources=[dict(name='S&P Dow Jones Indices - S&P 500' if t=='KXINXU' else 'Pyth - Gold')])


def market(s,ask=70,now=None):
    start=now or time.time()
    event=s+'-TEST'
    subject='S&P 500 index value' if s=='KXINXU' else '1-minute candlestick for gold'
    return dict(event_ticker=event,ticker=event+'-T100',market_type='binary',status='active',
        rules_primary='If the '+subject+' is above 100, then the market resolves to Yes.',
        rules_secondary='The settlement source determines the price.',notional_value_dollars='1.0000',
        floor_strike=100,strike_type='greater_or_equal' if s=='KXINXU' else 'greater',
        open_time=iso(start-100),close_time=iso(start+1800),yes_ask_dollars=str(ask/100),
        yes_bid_dollars=str((ask-2)/100),no_ask_dollars=str((102-ask)/100),
        no_bid_dollars=str((100-ask)/100),yes_ask_size_fp='20',yes_bid_size_fp='30')


class Exchange:
    def __init__(self):
        self.meta={s:series(s) for s in ['KXINXU','KXGOLDD']}
        self.markets={s:market(s,70+i*3) for i,s in enumerate(self.meta)}
        self.writes=[]
        self.positions=[]
        self.balance=2000
        self.mark=0
        self.parallel=set()
        self.barrier=None
        self.bid=68

    def get(self,path,**kw):
        if path=='series':return dict(series=list(self.meta.values()))
        if path=='events':return dict(events=[{'series_ticker':s} for s in self.meta])
        if path=='markets':
            self.parallel.add(threading.get_ident())
            if self.barrier:self.barrier.wait(timeout=3)
            return dict(markets=[self.markets[kw['series_ticker']]])
        raise AssertionError(path)

    def request(self,method,url,**kw):
        path=url.split('/v2/')[1]
        if method=='POST':
            assert path=='portfolio/events/orders' and kw['headers']['KALSHI-ACCESS-SIGNATURE']
            body=kw['json']
            self.writes.append(body)
            return Response(dict(order_id='fixture',client_order_id=body['client_order_id'],
                                 fill_count=body['count'],remaining_count='0.00'))
        if path.startswith('portfolio/'):
            return Response(dict(balance=self.balance,portfolio_value=self.mark,market_positions=self.positions,
                                 orders=[],deposits=[],withdrawals=[]))
        s=path.split('/')[1].split('-')[0]
        if path.startswith('series/'):return Response(dict(series=self.meta[s]))
        if path.endswith('/orderbook'):
            return Response(dict(orderbook_fp=dict(yes_dollars=[['.68','50']],no_dollars=[['.30','40']])))
        return Response(dict(market=dict(self.markets[s],yes_bid_dollars=str(self.bid/100))))


class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'worker.db'
        for p in (patch('socket.socket.connect',side_effect=AssertionError('Network forbidden')),
                  patch.object(bot,'LIVE',True),patch.object(bot,'DB_PATH',str(self.path))):
            p.start()
            self.addCleanup(p.stop)
        self.x=Exchange()
        api=bot.Kalshi('fixture','',base='https://mock.invalid/v2',session=self.x)
        api.key=ed25519.Ed25519PrivateKey.generate()
        self.h=bot.Helix(api,bot.Store(self.path))
        self.addCleanup(self.h.store.con.close)
        self.u=universe619.Universe(self.path,'',20,self.x)
        self.h.scanner.universe=self.u
        self.h.startup()
        self.start=int(time.time())-ev.PERIOD-60
        self.db=ev.Ledger(self.path.with_name('models.db'),self.start)
        self.addCleanup(self.db.db.close)

    def evidence(self,s='KXINXU',trial=85,n=100,wins=99):
        r=models.score(self.x.meta[s],self.x.markets[s],{},'yes',time.time(),20,lambda g:ev.EMPTY)
        for i in range(n):
            t=self.start+i*ev.PERIOD/n
            tick=s+'-HIST'+str(i)
            x=dict(r,trial=trial if i>=0 else 0,observed=t,ticker=tick,event=tick,
                   probability=.94 if trial==85 else .81)
            self.db.record([x],t)
            self.db.settle(tick,dict(ticker=tick,status='finalized',result='yes' if i<wins else 'no',
                           settlement_ts=iso(t+100)),t+101)
        return r['group']

    def test_concurrent_collection_and_no_unvalidated_entry(self):
        self.x.barrier=threading.Barrier(2)
        for _ in range(2):
            rows=self.u.cycle(self.db)
            self.assertEqual(len(rows),4)
            self.assertGreaterEqual(len(self.x.parallel),2)
            self.assertFalse(any(r['eligible'] for r in rows))
            self.h.scanner.scan()
        self.assertEqual(self.db.db.execute('SELECT count(*) FROM observations').fetchone()[0],4)
        self.assertFalse(self.x.writes)

    def test_rank_buy_dedupe_and_exit(self):
        self.evidence()
        self.evidence('KXGOLDD')
        self.u.cycle(self.db)
        picks=list(self.u.candidates())
        self.assertEqual(len(picks),2)
        self.assertGreater(picks[0][0],picks[1][0])
        self.assertEqual(picks[0][4],'KXINXU')
        self.h.scanner.scan()
        order,=self.x.writes
        self.assertEqual((order['side'],order['count'],order['price']),('bid','2.00','0.7000'))
        self.x.positions=[dict(ticker=order['ticker'],position_fp='2',fees_paid_dollars='.03',market_exposure_dollars='1.40')]
        self.x.balance=1857
        self.x.mark=140
        self.x.bid=79
        self.h.scanner.scan()
        self.assertTrue(self.x.writes[-1]['reduce_only'])
        self.assertEqual(len(self.x.writes),2)
        self.h.command('/stop')
        self.h.scanner.scan()
        self.assertEqual(len(self.x.writes),2)

    def test_shared_exposure_and_daily_limits(self):
        self.evidence()
        self.u.cycle(self.db)
        self.x.positions=[dict(ticker=s,position_fp='2',market_exposure_dollars='1.70')
                          for s in ('KXNBAPTS-EX','KXBTC15M-EX')]
        self.x.mark=340
        self.x.balance=1660
        self.assertEqual(self.h.account()['room'],160)
        self.h.scanner.scan()
        self.assertFalse(self.x.writes)
        self.x.positions=[]
        self.x.mark=0
        self.x.balance=1500
        self.h.scanner.scan()
        self.assertFalse(self.x.writes)

    def test_duplicate_after_fill(self):
        self.evidence()
        self.u.cycle(self.db)
        for _ in range(3):self.h.scanner.scan()
        self.assertEqual(len(self.x.writes),1)

    def test_terms_change_blocks_submit(self):
        self.evidence()
        self.u.cycle(self.db)
        self.x.markets['KXINXU']['rules_secondary']='Updated terms'
        with self.assertRaises(ValueError):self.h.scanner.scan()
        self.assertFalse(self.x.writes)

    def test_no_holdout_no_order(self):
        self.evidence(trial=0)
        rows=self.u.cycle(self.db)
        self.assertIn('holdout_below_100',[r['reason'] for r in rows])
        self.assertFalse(list(self.u.candidates()))

    def test_review_boundary_and_reset(self):
        group=self.evidence(trial=85,n=300,wins=298)
        end=self.start+ev.PERIOD
        self.assertEqual(self.db.review(end-1),set())
        self.assertEqual(self.db.review(end),{group})
        self.assertEqual(self.db.review(end+1),{group})
        self.assertFalse(self.db.review(end+ev.PERIOD))
        r=models.score(self.x.meta['KXINXU'],self.x.markets['KXINXU'],{},'yes',time.time(),20,
                       lambda g:self.db.stats(end)[g])
        self.assertTrue(r['eligible'])
        self.assertEqual(r['threshold'],.85)

    def test_missing_and_weak_evidence(self):
        self.assertFalse(ev.assess([(i%2,1,10,.01,.09) for i in range(99)]))
        self.assertFalse(ev.assess([(i%2,int(i<75),10,.01,.09) for i in range(100)]))
        self.assertFalse(ev.assess([(i%2,1,10 if i%2 else -1,.01,.09) for i in range(100)]))

    def test_unsupported_terms_and_fees(self):
        self.evidence()
        self.x.meta['KXINXU']['fee_type']='flat'
        self.x.markets['KXGOLDD']['rules_primary']='unmapped'
        rows=self.u.cycle(self.db)
        self.assertIn('rules_unverified',[r['reason'] for r in rows])
        self.assertIn('fee_or_size_unknown',[r['reason'] for r in rows])
        self.assertFalse(list(self.u.candidates()))

    def test_future_settlements_and_unresolved_cannot_promote(self):
        self.evidence(trial=85,n=100,wins=100)
        end=self.start+ev.PERIOD
        self.db.db.execute('UPDATE observations SET resolved=? WHERE ticker=?',(end+5,'KXINXU-HIST0'))
        self.assertFalse(self.db.review(end))
        self.assertEqual(next(iter(self.db.stats(end).values()))[0],99)

    def test_review_survives_restart(self):
        group=self.evidence(trial=85,n=300,wins=298)
        now=self.start+ev.PERIOD
        self.assertIn(group,self.db.review(now))
        second=ev.Ledger(self.path.with_name('models.db'),now+100)
        self.addCleanup(second.db.close)
        self.assertEqual(second.start,self.start)
        self.assertEqual(second.review(now+100),{group})

    def test_both_sides_same_market_blocked_after_prior_order(self):
        self.evidence()
        self.u.cycle(self.db)
        self.h.scanner.scan()
        self.u.cycle(self.db)
        self.h.scanner.scan()
        self.assertEqual(len(self.x.writes),1)

    def test_stale_cycle_expires(self):
        self.evidence()
        self.u.cycle(self.db)
        with patch('time.time',return_value=time.time()+90):
            self.assertEqual(list(self.u.candidates()),[])

    def test_source_outage_keeps_other_lanes(self):
        original=self.x.get
        def fail_one(path,**kw):
            if kw.get('series_ticker')=='KXINXU':raise TimeoutError()
            return original(path,**kw)
        self.x.get=fail_one
        self.assertEqual({x['series'] for x in self.u.cycle(self.db)},{'KXGOLDD'})
        self.assertEqual(self.u.errors['KXINXU'],1)

    def test_stock_price_vs_election(self):
        self.assertEqual(models.lane(dict(ticker='KXAA',category='Financials',title='AAPL stock price above $300')),'stock prices')
        self.assertEqual(models.lane(dict(ticker='KXCC',category='Elections',title='Vote share below 10%')),'elections')
        self.assertNotEqual(models.lane(dict(ticker='KXAAPL',category='Financials',title='Apple quarterly KPI')),'stock prices')

    def test_uncertain_sports_schedule_blocks(self):
        meta=series('KXNBAPTS','Sports')
        m=market(meta['ticker'])
        m.update(strike_type='greater',rules_primary='If Player records 20+ points in game originally scheduled today')
        r=models.score(meta,m,{},'yes',time.time(),20,lambda g:(400,399,200,199,300,1,5,True))
        self.assertEqual(r['reason'],'schedule_unknown')
        self.assertFalse(r['eligible'])

    def test_precision_and_fee_multiplier(self):
        self.assertEqual(models.fee(series('TEST'),2,70),3)
        self.assertEqual(models.fee(dict(series('TEST'),fee_multiplier=.5),2,70),2)
        r=models.score(series('KXINXU'),market('KXINXU',70.5),{},'yes',time.time(),20,lambda g:ev.EMPTY)
        self.assertEqual(r['reason'],'fractional_quote')
        self.assertIsNone(r['net'])

    def test_nextgen_and_weather_proxies(self):
        m=market('KXNFLPASSYDS')
        m.update(yes_sub_title='Tester: 100+',floor_strike=99.5)
        data={'players':{'tester':[(2025,i,110) for i in range(1,11)]}}
        self.assertAlmostEqual(models.proxy(series('KXNFLPASSYDS'),m,data,time.time()),11/12)
        m.update(event_ticker='KXHIGHNY-26DEC20',strike_type='greater',floor_strike=49)
        self.assertGreater(models.proxy(series('KXHIGHNY'),m,{'highs':{'26DEC20':55}},time.time()),.8)

    def test_end_to_end_prospective_training_and_validation(self):
        # Every pre-settlement prediction is frozen with only its own earlier labels.
        base=self.start
        s='KXINXU'
        for i in range(201):
            now=base+3600*i
            m=market(s,70,now)
            m.update(ticker=f'{s}-E{i}-T100',event_ticker=f'{s}-E{i}')
            evidence=self.db.stats(now)
            row=models.score(self.x.meta[s],m,{},'yes',now,20,lambda g:evidence.get(g,ev.EMPTY))
            self.assertEqual(row['n'],i)
            self.assertEqual(row['test_n'],max(0,i-100))
            self.assertEqual(row['eligible'],i==200)
            self.db.record([row],now)
            result=dict(m,status='finalized',settlement_ts=iso(now+1850),result='yes')
            self.db.settle(m['ticker'],result,now+1800)
            self.assertEqual(self.db.stats(now+1801).get(row['group'],ev.EMPTY)[0],i)
            self.db.settle(m['ticker'],result,now+1900)
        self.u.cycle(self.db)
        self.h.scanner.scan()
        self.assertEqual(len(self.x.writes),1)
        self.assertEqual(self.x.writes[0]['ticker'],self.x.markets[s]['ticker'])

    def test_failed_review_reverts_to_85(self):
        group=self.evidence(trial=75,n=300,wins=260)
        after=self.start+ev.PERIOD*2
        data=self.db.stats(after)
        self.assertFalse(data[group][-1])
        r=models.score(self.x.meta['KXINXU'],self.x.markets['KXINXU'],{},'yes',time.time(),20,
                       lambda g:data[g])
        self.assertEqual(r['threshold'],.85)
        self.assertFalse(r['eligible'])

    def test_paper_only_learning_and_exactly_once(self):
        import online619
        now=time.time()
        m=market('KXINXU')
        m['rules_primary']='Unmapped event with no execution authority'
        row=models.score(self.x.meta['KXINXU'],m,{},'yes',now,20,lambda k:ev.EMPTY)
        self.assertFalse(row['learn'])
        self.db.record([row,row],now)
        self.assertEqual(self.db.db.execute('SELECT count(*) FROM paper').fetchone()[0],1)
        self.assertEqual(self.db.db.execute('SELECT count(*) FROM observations').fetchone()[0],0)
        self.assertEqual(self.db.due(now+2200),[row['ticker']])
        result=dict(m,status='finalized',settlement_ts=iso(now+2000),result='yes')
        self.db.settle(m['ticker'],result,now+1000)
        self.assertIn('new labels 0',online619.report(self.db.db))
        for _ in range(2):self.db.settle(m['ticker'],result,now+2200)
        self.assertIn('new labels 1',online619.report(self.db.db))
        self.assertEqual(self.db.db.execute('SELECT json_extract(data,"$[0]") FROM expert_states WHERE k=?',
                                           (row['learner'],)).fetchone()[0],1)
        self.assertEqual(self.db.stats(now+2300),{})
        self.assertFalse(self.x.writes)

    def test_warm_start_once_and_online_change(self):
        import online619
        current=ev.Ledger(self.path.with_name('warm.db'),time.time())
        self.addCleanup(current.db.close)
        sql='SELECT sum(json_extract(data,"$[0]")) FROM expert_states'
        n=current.db.execute(sql).fetchone()[0]
        self.assertEqual(n,25049)
        online619.setup(current.db,time.time())
        self.assertEqual(current.db.execute(sql).fetchone()[0],n)
        state=None
        for i in range(40):
            p,experts=online619.forecast(state,.6,.8)
            state=online619.update(state,experts,1)
        self.assertGreater(p,.6)
        for i in range(100):
            p,experts=online619.forecast(state,.6,.8)
            state=online619.update(state,experts,0)
        self.assertLess(p,.6)

    def test_void_never_treated_as_directional_win(self):
        now=time.time()
        m=market('KXINXU')
        r=models.score(self.x.meta['KXINXU'],m,{},'yes',now,20,lambda k:ev.EMPTY)
        self.db.record([r],now)
        result=dict(m,status='finalized',settlement_ts=iso(now+2000),result='yes',settlement_value_dollars='0.51')
        self.db.settle(m['ticker'],result,now+2200)
        self.assertEqual(self.db.stats(now+2300),{})
        self.assertIsNone(self.db.db.execute('SELECT y FROM paper').fetchone()[0])
