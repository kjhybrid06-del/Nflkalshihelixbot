import unittest,time,datetime as dt
from unittest.mock import patch
import test_universe619 as fixture
import operations619 as ops
import market_models

class Production(unittest.TestCase):
    setUp=fixture.Tests.setUp
    evidence=fixture.Tests.evidence
    def production(self):
        self.u.production=self.h.production=True
        self.x.base=self.h.api.base
        self.h.contact=time.time()
        self.evidence()
    def test_closed_without_independent_audit(self):
        self.production()
        self.assertIn('forward_review_or_model_missing',{r['reason'] for r in self.u.cycle(self.db)})
        self.h.scanner.scan()
        self.assertEqual(self.x.writes,[])
        self.assertIn('disabled',self.h.command('/approve anything'))
    def test_audited_mock(self):
        self.production()
        r=next(r for r in self.u.cycle(self.db) if r['reason']=='forward_review_or_model_missing')
        original=self.h.api.call
        def fetch(method,path,**kwargs):
            if path.startswith('events/'):
                return {'event':dict(event_ticker=r['event'],series_ticker=r['series'])}
            return original(method,path,**kwargs)
        with patch.object(ops,'certified',return_value=True),patch.object(self.h.api,'call',side_effect=fetch):
            self.u.cycle(self.db)
            self.assertIn('Filled',self.h.scanner.scan()[0])
            self.h.scanner.scan()
            self.assertEqual(len(self.x.writes),1)
            self.h.command('/stop')
            self.h.startup()
            self.assertFalse(self.h.store.get('armed'))
    def test_no_old_review_relaxation(self):
        r=market_models.score(self.x.meta['KXINXU'],self.x.markets['KXINXU'],{},'yes',time.time(),20,
                              lambda _: (300,260,300,299,200,1,4,True))
        self.assertEqual(r['threshold'],.85)
        self.assertFalse(r['eligible'])
    def test_schedule(self):
        t=dt.datetime(2026,12,20,7,tzinfo=ops.CT)
        self.assertIsNone(ops.morning(self.h,t-dt.timedelta(seconds=1)))
        self.assertIn('evening',ops.morning(self.h,t))
        self.h.store.put('morning','2026-12-20')
        self.assertIsNone(ops.morning(self.h,t))
        self.assertGreater(ops.reserve(t),ops.reserve(t.replace(hour=21)))
    def test_uncertain(self):
        self.h.store.new('a',dict(ticker='F',qty=2))
        self.h.store.claim('a','cid')
        ops.reconcile(self.h)
        self.assertEqual(self.h.store.unknown(),1)
        with patch.object(self.h.api,'orders',return_value=[dict(ticker='F',order_id='oid',client_order_id='cid',
             status='executed',remaining_count_fp='0',fill_count_fp='2')]):
            ops.reconcile(self.h)
            self.assertFalse(self.h.store.unknown())
