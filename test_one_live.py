import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import time

import bot
import market_models
import evidence619
from test_universe619 import Exchange
from test_bot import Response
from cryptography.hazmat.primitives.asymmetric import ed25519


class SingleOrderTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'worker.db'
        for p in (patch('socket.socket.connect',side_effect=AssertionError('no network')),
                  patch.object(bot,'LIVE',True),patch.object(bot,'CHAT','123'),
                  patch.object(bot,'FEE_RESERVE_CENTS',20),patch.object(bot,'DB_PATH',str(self.path))):
            p.start()
            self.addCleanup(p.stop)
        self.x=Exchange()
        self.api=bot.Kalshi('fixture','',base='https://external-api.kalshi.com/trade-api/v2',session=self.x)
        self.api.key=ed25519.Ed25519PrivateKey.generate()
        self.h=self.worker()

    def worker(self):
        h=bot.OneLiveOrder(self.api,bot.Store(self.path))
        self.addCleanup(h.store.con.close)
        h.scanner.universe=bot.universe619.Universe(self.path,self.api.base,20,self.x)
        s='KXINXU'
        row=market_models.score(self.x.meta[s],self.x.markets[s],{},'yes',time.time(),20,lambda _:evidence619.EMPTY)
        h.scanner.universe.current=((row,),{},time.time(),time.time()+999)
        h.startup()
        return h

    def preview(self):
        msg=self.h.command('/test2')
        self.assertIn('REAL MONEY',msg)
        self.assertEqual(self.x.writes,[])
        return '/confirm2 '+self.h.preview[0]

    def test_real_route_mocked_lock_after_restart(self):
        cmd=self.preview()
        self.assertIn('FILLED 2.00/2',self.h.command(cmd))
        o,=self.x.writes
        self.assertEqual((o['count'],o['price'],o['time_in_force']),('2.00','0.7000','fill_or_kill'))
        self.assertLessEqual(2*(70+20),200)
        self.assertIn('LOCKED',self.h.command(cmd))
        other=self.worker()
        self.assertIn('LOCKED',other.command('/test2'))
        for command in ('/arm','/auto on','/buy FAKE yes 2','/approve fake','/resumecheck'):
            other.command(command)
        self.assertFalse(other.store.get('armed'))
        self.assertEqual(len(self.x.writes),1)

    def test_stop(self):
        cmd=self.preview()
        self.h.command('/stop')
        self.h.command(cmd)
        self.assertEqual(self.x.writes,[])

    def test_expired(self):
        cmd=self.preview()
        with patch('time.time',return_value=time.time()+50):
            self.assertIn('expired',self.h.command(cmd))
        self.assertFalse(self.x.writes)

    def test_no_fill_is_not_success(self):
        cmd=self.preview()
        original=self.x.request
        def zero(method,*args,**kw):
            r=original(method,*args,**kw)
            return Response(dict(order_id='id',fill_count='0.00')) if method=='POST' else r
        with patch.object(self.x,'request',side_effect=zero):
            self.assertIn('NO FILL',self.h.command(cmd))
            self.h.command(cmd)
        self.assertEqual(len(self.x.writes),1)

    def test_timeout_blocks_second_submission(self):
        cmd=self.preview()
        original=self.x.request
        def timeout(method,*args,**kw):
            r=original(method,*args,**kw)
            if method=='POST':raise TimeoutError
            return r
        with patch.object(self.x,'request',side_effect=timeout):
            self.assertIn('UNKNOWN',self.h.command(cmd))
            self.h.command(cmd)
        self.assertEqual(len(self.x.writes),1)
        self.assertTrue(self.h.store.unknown())

    def test_daily_limit_after_preview(self):
        cmd=self.preview()
        self.x.balance-=500
        with self.assertRaises(RuntimeError):self.h.command(cmd)
        self.assertEqual(self.x.writes,[])

    def test_changed_quote(self):
        cmd=self.preview()
        self.x.markets['KXINXU']['yes_ask_dollars']='.71'
        self.h.command(cmd)
        self.assertFalse(self.x.writes)

    def test_disabled(self):
        with patch.object(bot,'LIVE',False):
            self.assertIn('must be true',self.h.command('/test2'))
        self.assertFalse(self.x.writes)
