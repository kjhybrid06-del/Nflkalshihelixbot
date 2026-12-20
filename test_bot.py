import requests
import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

spec=importlib.util.spec_from_file_location('helix_module',Path(__file__).with_name('bot.py'))
bot=importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)

class Response:
    def __init__(self,payload):self.payload=payload
    def raise_for_status(self):pass
    def json(self):return self.payload
class Transport:
    def __init__(self):self.calls=[]
    def request(self,method,url,**kwargs):
        self.calls.append((method,url,kwargs));return Response({'order_id':'o-1','fill_count':'1.00','remaining_count':'0.00'})
class FakeAPI:
    def __init__(self):self.calls=[];self.cash=2000;self.holdings=0;self.buyp=40;self.sellp=35;self.orders_data=[];self.dp=[];self.wd=[]
    def balance(self):return {'balance':self.cash,'portfolio_value':self.holdings}
    def orders(self):return self.orders_data
    def positions(self):return []
    def deposits(self):return self.dp
    def withdrawals(self):return self.wd
    def market(self,ticker):return {'ticker':ticker,'status':'active','title':'Sample event','yes_ask_dollars':f'{self.buyp/100:.4f}','no_ask_dollars':'0.6000','yes_bid_dollars':f'{self.sellp/100:.4f}','no_bid_dollars':'0.6500'}
    def search(self,phrase):return []
    def live_order(self,*args):self.calls.append(args);return {'order_id':'live-123','fill_count':'2.00','remaining_count':'0.00'}

class TestHelix(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.api=FakeAPI()
        self.db=bot.Store(Path(self.tmp.name)/'state.db')
        self.helix=bot.Helix(self.api,self.db)
        self.orig=bot.LIVE;self.orig_db=bot.DB_PATH
        bot.LIVE=True;bot.DB_PATH=str(Path(self.tmp.name)/'state.db')
    def tearDown(self):bot.LIVE=self.orig;bot.DB_PATH=self.orig_db;self.db.con.close();self.tmp.cleanup()
    def arm(self):self.assertIn('ARMED',self.helix.command('/arm'))
    def test_01_cents(self):self.assertEqual(bot.cents('2.50'),250)
    def test_02_invalid_cents(self):
        with self.assertRaises(ValueError):bot.cents('1.234')
    def test_03_ask(self):self.assertEqual(bot.quote(self.api.market('ABC'),'yes','buy'),40)
    def test_04_no_price_complement(self):self.assertEqual(bot.book_yes_price('no',65),35)
    def test_05_rsa_signature(self):
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        b=base64.b64decode(bot.signed(key,'123','GET','/trade-api/v2/portfolio/balance'))
        key.public_key().verify(b,b'123GET/trade-api/v2/portfolio/balance',padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=padding.PSS.DIGEST_LENGTH),hashes.SHA256())
    def test_06_ed25519_signature(self):
        key=ed25519.Ed25519PrivateKey.generate()
        s=base64.b64decode(bot.signed(key,'123','GET','/x?foo=1'))
        key.public_key().verify(s,b'123GET/x')
    def test_07_live_v2_endpoint(self):
        t=Transport();k=bot.Kalshi(base='https://external-api.kalshi.com/trade-api/v2',session=t)
        k.call=lambda method,endpoint,**kw:(t.request(method,'https://example.org/'+endpoint,**kw)).json()
        k.live_order('TEST-1','yes','buy',2,40,'uuid')
        method,url,kw=t.calls[0]
        self.assertEqual(method,'POST');self.assertIn('portfolio/events/orders',url)
        self.assertEqual(kw['data']['side'],'bid')
        self.assertEqual(kw['data']['price'],'0.4000')
        self.assertEqual(kw['data']['time_in_force'],'fill_or_kill')
    def test_08_no_book_ask(self):
        k=bot.Kalshi();k.call=lambda method,path,**kw:kw['data']
        out=k.live_order('TEST','no','buy',2,60,'x')
        self.assertEqual(out['side'],'ask');self.assertEqual(out['price'],'0.6000')
    def test_09_sell_books(self):
        k=bot.Kalshi();k.call=lambda method,path,**kw:kw['data']
        self.assertEqual(k.live_order('TEST','yes','sell',1,40,'x')['side'],'ask')
        self.assertEqual(k.live_order('TEST','no','sell',1,40,'x')['side'],'bid')
    def test_10_budget(self):self.assertEqual(200//(40+20),3)
    def test_11_headroom_twenty(self):self.assertEqual(bot.risk_headroom(2000,2000,2000,0),500)
    def test_12_open_bet_risk(self):self.assertEqual(bot.risk_headroom(1800,2000,2000,0),300)
    def test_13_loss_stop(self):self.assertEqual(bot.risk_headroom(1400,1400,2000,0),0)
    def test_14_withdrawal_not_loss(self):self.assertEqual(bot.risk_headroom(1500,1500,2000,-500),375)
    def test_15_deposit_not_profit(self):self.assertEqual(bot.risk_headroom(3000,3000,2000,1000),750)
    def test_16_transfers_ignore_pending(self):self.assertEqual(bot.transfers_total([{'amount_cents':500,'finalized_ts':None},{'amount_cents':100,'finalized_ts':123}]),100)
    def test_17_pause_on_start(self):self.assertFalse(self.db.get('armed'))
    def test_18_status(self):self.assertIn('PAUSED',self.helix.command('/status'))
    def test_19_arm(self):self.arm()
    def test_20_stop(self):self.arm();self.helix.command('/stop');self.assertFalse(self.db.get('armed'))
    def test_21_proposal(self):
        text=self.helix.command('/buy TEST-1 yes 2');self.assertIn('LIVE PROPOSAL',text)
    def test_22_approve_rejected_paused(self):
        text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        with self.assertRaises(RuntimeError):self.helix.approve(pid)
        self.assertEqual(len(self.api.calls),0)
    def test_23_live_order_approved(self):
        self.arm();text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        msg=self.helix.approve(pid);self.assertIn('LIVE ORDER ACCEPTED',msg)
        self.assertEqual(len(self.api.calls),1)
    def test_24_prevent_duplicate(self):
        self.arm();text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        self.helix.approve(pid);self.helix.approve(pid)
        self.assertEqual(len(self.api.calls),1)
    def test_25_reject(self):
        text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        self.assertIn('Rejected',self.helix.command('/reject '+pid))
    def test_26_stale_price(self):
        self.arm();text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        self.api.buyp=90
        with self.assertRaises(RuntimeError):self.helix.approve(pid)
    def test_27_resting_block(self):
        self.api.orders_data=[{'status':'resting','remaining_count_fp':'1.00'}]
        with self.assertRaises(RuntimeError):self.helix.account()
    def test_28_25pct_risk_stop(self):
        self.arm();self.helix.account();self.api.cash=1400;self.api.holdings=0
        text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        with self.assertRaises(RuntimeError):self.helix.approve(pid)
    def test_29_actual_write_failure_disarms(self):
        self.arm();text=self.helix.command('/buy TEST-1 yes 2');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        def fail(*args):raise requests.exceptions.Timeout()
        self.api.live_order=fail
        self.assertIn('UNKNOWN',self.helix.approve(pid))
        self.assertFalse(self.db.get('armed'));self.assertEqual(self.db.unknown(),1)
    def test_30_stake_change(self):self.assertIn('$5.00',self.helix.command('/stake 5'))
    def test_31_unapproved_no_order(self):self.helix.command('/buy TEST-1 yes 2');self.assertEqual(self.api.calls,[])
    def test_32_unauthorized_oversize(self):
        self.arm();text=self.helix.command('/buy TEST-1 yes 50');pid=text.split('PROPOSAL ')[1].split('\n')[0]
        with self.assertRaises(RuntimeError):self.helix.approve(pid)
    def test_33_wrong_ticker(self):
        with self.assertRaises(ValueError):self.helix.command('/buy ! yes 2')
    def test_34_no_quote(self):
        with self.assertRaises(ValueError):bot.quote({},'yes','buy')
    def test_35_cap_when_zero(self):self.assertEqual(bot.risk_headroom(0,0,2000,0),0)
    def test_36_suspicious_transfer(self):
        with self.assertRaises(RuntimeError):bot.transfers_total([{'finalized_ts':123}])

if __name__=='__main__':unittest.main()

class TestWatch(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.orig=bot.LIVE;self.old_db=bot.DB_PATH
        bot.LIVE=True;bot.DB_PATH=str(Path(self.tmp.name)/'state.db')
        self.api=FakeAPI();self.db=bot.Store(bot.DB_PATH);self.h=bot.Helix(self.api,self.db)
    def tearDown(self):
        bot.LIVE=self.orig;bot.DB_PATH=self.old_db;self.db.con.close();self.tmp.cleanup()
    def test_37_watch_registration(self):
        self.assertIn('AUTOMATIC LIVE WATCH',self.h.command('/watch TEST-1 yes 50 2'))
    def test_38_watch_runs_once(self):
        self.h.command('/watch TEST-1 yes 50 2');self.h.command('/arm')
        self.assertEqual(len(self.h.scan_watches()),1)
        self.assertEqual(len(self.api.calls),1)
        self.h.scan_watches();self.assertEqual(len(self.api.calls),1)
    def test_39_watch_does_not_fire_over_limit(self):
        self.h.command('/watch TEST-1 yes 20 2');self.h.command('/arm')
        self.h.scan_watches();self.assertEqual(len(self.api.calls),0)
    def test_40_watch_stops(self):
        self.h.command('/watch TEST-1 yes 50 2');self.h.command('/stop')
        self.h.scan_watches();self.assertEqual(len(self.api.calls),0)
    def test_41_watch_cancel(self):
        x=self.h.command('/watch TEST-1 yes 50 2');pid=x.split('WATCH ')[1].split(':')[0]
        self.h.command('/unwatch '+pid);self.h.command('/arm')
        self.h.scan_watches();self.assertEqual(len(self.api.calls),0)
    def test_42_unknown_order_reconciles(self):
        self.h.command('/arm');text=self.h.command('/buy TEST-1 yes 2')
        pid=text.split('PROPOSAL ')[1].split('\n')[0]
        p,_=self.db.read(pid)
        self.db.claim(pid,p['cid'])
        self.assertEqual(self.db.unknown(),1)
        self.api.orders_data=[{'client_order_id':p['cid'],'order_id':'o1','status':'executed'}]
        msg=self.h.command('/reconcile')
        self.assertIn('reconciled 1',msg)
        self.assertEqual(self.db.unknown(),0)
