from diagnostics619 import Rejection
import refresh
import universe619
import autonomous
import contracts
import prediction
import decision
import intelligence
"""HELIX: real-money Kalshi event-contract Telegram operator (V2 orders).

No mock execution. Manual orders and separately enabled autonomous trading;
market analysis is price-based, NOT a sports probability model. Runs as one
Railway worker with a mounted persistent /data volume. Auto-start follows the live flag and persistent stop state.
"""
import base64
import datetime as dt
import json
import os
import re
import sqlite3
import time
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import requests
import nextgen
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from dotenv import load_dotenv
load_dotenv()

D = Decimal
BASE = os.getenv('KALSHI_BASE_URL', 'https://external-api.kalshi.com/trade-api/v2').rstrip('/')
KEY_ID = os.getenv('KALSHI_API_KEY_ID', '')
KEY_PEM = os.getenv('KALSHI_PRIVATE_KEY', '').replace('\\n', '\n')
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
CHAT = os.getenv('TELEGRAM_CHAT_ID', '')
DB_PATH = os.getenv('HELIX_DB_PATH', '/data/helix.sqlite3')
LIVE = os.getenv('LIVE_TRADING_ENABLED', 'false').lower() == 'true'
FEE_RESERVE_CENTS = max(20, int(os.getenv('FEE_RESERVE_CENTS_PER_CONTRACT', '20')))
POLL_SECONDS = max(4, int(os.getenv('POLL_SECONDS', '8')))
HTTP = requests.Session()


def cents(value):
    n = D(str(value))
    if not n.is_finite() or n < 0 or n != n.quantize(D('.01')):
        raise ValueError('Use a nonnegative amount with up to two decimals')
    return int(n * 100)


def dollars(value): return f'${D(value)/100:,.2f}'
def today(): return dt.datetime.now(dt.timezone.utc).date().isoformat()


def signed(key, timestamp, method, path):
    msg = f'{timestamp}{method.upper()}{path.split("?")[0]}'.encode()
    if isinstance(key, ed25519.Ed25519PrivateKey): signature = key.sign(msg)
    elif isinstance(key, rsa.RSAPrivateKey):
        signature = key.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                       salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    else: raise ValueError('Unsupported private key algorithm')
    return base64.b64encode(signature).decode()


class Kalshi:
    def __init__(self, key_id=KEY_ID, pem=KEY_PEM, base=BASE, session=None):
        self.key_id, self.base, self.session = key_id, base, session or HTTP
        self.key = serialization.load_pem_private_key(pem.encode(),password=None) if pem else None

    def call(self, method, endpoint, params=None, data=None):
        url = self.base + '/' + endpoint.lstrip('/')
        headers = {'Accept':'application/json'}
        if endpoint.startswith('portfolio/') or method != 'GET':
            if not self.key_id or not self.key: raise RuntimeError('Kalshi key or API ID missing')
            stamp = str(int(time.time()*1000))
            headers.update({'KALSHI-ACCESS-KEY':self.key_id,
                'KALSHI-ACCESS-TIMESTAMP':stamp,
                'KALSHI-ACCESS-SIGNATURE':signed(self.key,stamp,method,urlparse(url).path)})
        try:
            reply=self.session.request(method,url,params=params,json=data,headers=headers,timeout=15)
            reply.raise_for_status()
            return reply.json()
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 'unknown'
            raise Rejection('kalshi_http_error',http=status) from None

    def page(self, endpoint, field):
        all_rows=[]; cursor=None
        for _ in range(50):
            params={'limit':200}
            if cursor:params['cursor']=cursor
            response=self.call('GET',endpoint,params=params)
            rows=response.get(field)
            if not isinstance(rows,list): raise RuntimeError(f'Malformed {field} response')
            all_rows.extend(rows); cursor=response.get('cursor')
            if not cursor:return all_rows
        raise RuntimeError(f'{field} pagination safety cap exceeded')

    def balance(self): return self.call('GET','portfolio/balance')
    def orders(self): return self.page('portfolio/orders','orders')
    def positions(self): return self.page('portfolio/positions','market_positions')
    def deposits(self): return self.page('portfolio/deposits','deposits')
    def withdrawals(self): return self.page('portfolio/withdrawals','withdrawals')
    def market(self,ticker): return self.call('GET','markets/'+ticker)['market']
    def search(self,phrase):
        result=[]; cursor=None
        for _ in range(10):
            params={'limit':200,'status':'open'}
            if cursor:params['cursor']=cursor
            response=self.call('GET','markets',params=params)
            for m in response.get('markets',[]):
                hay=' '.join(str(m.get(k,'')) for k in ('title','ticker','subtitle','event_ticker')).lower()
                if phrase.lower() in hay:result.append(m)
            cursor=response.get('cursor')
            if not cursor:break
        return result

    def live_order(self,ticker,outcome,action,quantity,yes_price,client_id):
        """Kalshi V2 single YES book. FOK avoids resting/unfilled orders."""
        if outcome not in ('yes','no') or action not in ('buy','sell'):
            raise ValueError('Invalid order outcome or action')
        if quantity<1 or not 1<=yes_price<=99:raise ValueError('Invalid order quantity or price')
        book_side = 'bid' if ((outcome=='yes') == (action=='buy')) else 'ask'
        body={'ticker':ticker,'client_order_id':client_id,'side':book_side,
              'count':f'{quantity}.00','price':f'{D(yes_price)/100:.4f}',
              'time_in_force':'fill_or_kill','self_trade_prevention_type':'taker_at_cross',
              'cancel_order_on_pause':True}
        if action=='sell':
            body.update(reduce_only=True,time_in_force='immediate_or_cancel')
        return self.call('POST','portfolio/events/orders',data=body)


def quote(m,outcome,action):
    name=f'{outcome}_{"ask" if action=="buy" else "bid"}'
    dollars = m.get(name+'_dollars')
    raw = dollars if dollars is not None else m.get(name)
    if raw is None:
        raise Rejection('missing_'+name)
    try:
        n = D(str(raw)) * (100 if dollars is not None else 1)
    except ArithmeticError:
        raise Rejection('malformed_'+name) from None
    if not n.is_finite() or not 0<n<100:
        raise Rejection('unusable_'+name)
    if n!=n.to_integral_value():
        raise Rejection('fractional_cent_'+name,quote_c=float(n))
    p=int(n)
    return p


def book_yes_price(outcome, price):return price if outcome=='yes' else 100-price

def transfers_total(rows):
    total=0
    for row in rows:
        if row.get('finalized_ts') is not None and row.get('status','applied')=='applied':
            if 'amount_cents' not in row:raise RuntimeError('Transfer record is incomplete')
            total+=int(row['amount_cents'])
    return total


def account_values(data):
    cash=int(data['balance']); holdings=int(data['portfolio_value'])
    if cash<0 or holdings<0:raise RuntimeError('Negative account holdings unsupported')
    return cash,cash+holdings


def risk_headroom(cash,equity,baseline,net_transfers):
    # Conservative: assume prepaid open contracts go to ZERO, no winning payouts.
    threshold=baseline+net_transfers-int(D(equity)*D('.25'))
    return max(0,cash-threshold)


class Store:
    def __init__(self,path=DB_PATH):
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        self.con=sqlite3.connect(path,timeout=5,isolation_level=None)
        self.con.execute('PRAGMA journal_mode=WAL')
        self.con.execute('CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
        self.con.execute('CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY,v TEXT NOT NULL,status TEXT NOT NULL)')
        self.con.execute('CREATE TABLE IF NOT EXISTS submissions(client_id TEXT PRIMARY KEY,proposal_id TEXT UNIQUE,status TEXT NOT NULL,reply TEXT)')
        self.put('armed',False) # ALWAYS disarm on restart

    def get(self,k,default=None):
        r=self.con.execute('SELECT v FROM settings WHERE k=?',(k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self,k,v):
        self.con.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(k,json.dumps(v)))

    def new(self,pid,detail):
        self.con.execute('INSERT INTO proposals VALUES (?,?,?)',(pid,json.dumps(detail),'pending'))

    def read(self,pid):
        r=self.con.execute('SELECT v,status FROM proposals WHERE id=?',(pid,)).fetchone()
        return (json.loads(r[0]),r[1]) if r else (None,None)

    def mark(self,pid,status):self.con.execute('UPDATE proposals SET status=? WHERE id=?',(status,pid))

    def claim(self,pid,client_id):
        try:
            self.con.execute('BEGIN IMMEDIATE')
            r=self.con.execute('SELECT status FROM proposals WHERE id=?',(pid,)).fetchone()
            if not r or r[0]!='pending':
                self.con.execute('ROLLBACK');return False
            self.con.execute('UPDATE proposals SET status=? WHERE id=?',('submitting',pid))
            self.con.execute('INSERT INTO submissions VALUES (?,?,?,NULL)',(client_id,pid,'unknown'))
            self.con.execute('COMMIT');return True
        except Exception:
            if self.con.in_transaction:self.con.execute('ROLLBACK')
            raise

    def confirmed(self,pid,client_id,response):
        self.con.execute('UPDATE submissions SET status=?,reply=? WHERE client_id=?',
                         ('accepted',json.dumps(response),client_id))
        self.mark(pid,'submitted')

    def unknown(self):
        return self.con.execute("SELECT COUNT(*) FROM submissions WHERE status='unknown'").fetchone()[0]

    def unknown_ids(self):
        return [r[0] for r in self.con.execute("SELECT client_id FROM submissions WHERE status='unknown'")]

    def order_reconciled(self, client_id, response):
        self.con.execute('UPDATE submissions SET status=?,reply=? WHERE client_id=?',
                         ('found',json.dumps(response),client_id))


class Helix:
    def __init__(self,api=None,store=None):
        self.api=api or Kalshi();self.store=store or Store()
        self.watches_enabled=False
        self.scanner=autonomous.Scanner(self,quote,FEE_RESERVE_CENTS)

    def account(self):
        cash,equity=account_values(self.api.balance())
        resting=[x for x in self.api.orders() if x.get('status')=='resting' and D(str(x.get('remaining_count_fp','1')))>0]
        if resting:raise RuntimeError(f'{len(resting)} resting orders detected; resolve before trading')
        deposits=self.api.deposits();withdrawals=self.api.withdrawals()
        # Avoid classifying cash from unsettled transfers as trading profit.
        pending=[r for r in deposits+withdrawals if r.get('finalized_ts') is None
                 and r.get('status') not in ('failed','canceled','cancelled','rejected')]
        if pending:raise RuntimeError('Unfinalized account transfer; pause trading until settled')
        total_transfers=transfers_total(deposits)-transfers_total(withdrawals)
        anchor=self.store.get('anchor')
        if not anchor or anchor['day']!=today():
            anchor={'day':today(),'equity':equity,'transfers':total_transfers}
            self.store.put('anchor',anchor)
        net_transfers=total_transfers-anchor['transfers']
        risk=int(D(equity)*D('.25'))
        room=risk_headroom(cash,equity,anchor['equity'],net_transfers)
        exposure=equity-cash
        basis=sum(abs(D(str(x['market_exposure_dollars'])))*100
                  for x in self.api.positions() if autonomous.position(x))
        room=max(0,min(room,risk-max(exposure,basis)))
        loss=max(0,anchor['equity']+net_transfers-equity)
        if loss>=500:self.store.put('halt_day',anchor['day'])
        halted=self.store.get('halt_day')==anchor['day']
        daily_room=0 if halted else max(0,500-loss-exposure)
        return {'daily_room':daily_room,'cash':cash,'equity':equity,'risk':risk,'room':room,'net_transfers':net_transfers,'daily_loss':max(0,anchor['equity']+net_transfers-equity)}

    def startup(self):
        """After historical seeding, enable eligible autonomous orders on live deployments."""
        self.watches_enabled=False
        if self.store.unknown() or self.store.get('emergency_stop',False):
            self.scanner.mode='off'
            self.store.put('armed',False)
            return 'STOPPED or unresolved. Check /status and /orders.'
        if not LIVE or self.store.get('auto_preference','on')!='on':
            self.scanner.mode=self.store.get('auto_preference','learn') if LIVE else 'learn'
            return 'Live disabled or auto off. Check /status.'
        if DB_PATH=='/data/helix.sqlite3' and not os.path.ismount('/data'):
            raise RuntimeError('Missing persistent volume')
        self.store.put('armed',True)
        self.scanner.mode='on'
        return 'LIVE AUTO ON. /stop halts orders. /auto shows eligibility.'

    def ready(self):
        if not LIVE:raise RuntimeError('LIVE_TRADING_ENABLED is not true')
        if self.store.unknown():raise RuntimeError('Unresolved order submission; manual reconciliation required')
        if not self.store.get('armed',False):raise RuntimeError('Trading is paused; send /arm')
        if DB_PATH=='/data/helix.sqlite3' and not os.path.ismount('/data'):
            raise RuntimeError('Mount a Railway persistent volume at /data')

    def propose(self,ticker,outcome,budget):
        if outcome not in ('yes','no') or not re.fullmatch(r'[A-Z0-9-]{3,120}',ticker):
            raise ValueError('Provide an exact ticker and yes/no outcome')
        allocation=cents(budget)
        m=self.api.market(ticker)
        if m.get('status')!='active':raise RuntimeError('Market is not active')
        price=quote(m,outcome,'buy')
        qty=allocation//(price+FEE_RESERVE_CENTS)
        if qty<1:raise RuntimeError('Budget insufficient for quote plus fee reserve')
        pid=uuid.uuid4().hex[:8]
        self.store.new(pid,{'ticker':ticker,'outcome':outcome,'price':price,'qty':qty,
            'max_cents':allocation,'created':time.time(),'cid':str(uuid.uuid4()),'action':'buy'})
        return (f'🔴 HELIX LIVE PROPOSAL {pid}\n{m.get("title","Unknown market")}\n'
                f'{ticker} {outcome.upper()} {qty} contracts at {price}¢\n'
                f'Modeled total maximum incl. fee reserve: {dollars(qty*(price+FEE_RESERVE_CENTS))}\n'
                f'Gross payout if winning: {dollars(qty*100)}\n'
                'No validated sports prediction is available. /approve '+pid+' or /reject '+pid+' within 120s.')

    def sell_proposal(self,ticker,outcome,qty):
        if outcome not in ('yes','no') or not re.fullmatch(r'[A-Z0-9-]{3,120}',ticker) or qty<1:
            raise ValueError('Invalid sell request')
        m=self.api.market(ticker);price=quote(m,outcome,'sell')
        pid=uuid.uuid4().hex[:8]
        self.store.new(pid,{'ticker':ticker,'outcome':outcome,'price':price,'qty':qty,
            'created':time.time(),'cid':str(uuid.uuid4()),'action':'sell'})
        return (f'🔴 LIVE SELL {pid}: {ticker} {outcome.upper()} {qty} contracts '
                f'at {price}¢, gross {dollars(qty*price)} before fees. /approve {pid}')

    def approve(self,pid):
        p,status=self.store.read(pid)
        if not p or status!='pending':return 'Proposal missing or already processed.'
        if time.time()-p['created']>120:
            self.store.mark(pid,'expired');return 'Proposal expired; request a new quote.'
        self.ready(); acct=self.account()
        if p.get('one_live') and (p['action']!='buy' or p['max_cents']!=200 or p['qty']<1):
            return 'Invalid one-time proposal.'
        m=self.api.market(p['ticker'])
        if m.get('status')!='active':raise RuntimeError('Market no longer active')
        fresh=quote(m,p['outcome'],p['action'])
        if p.get('auto_series'):
            if self.scanner.mode!='on' or m.get('ticker')!=p['ticker']:
                raise RuntimeError('Auto disabled or ticker mismatch')
            if p['action']=='buy':
                if fresh!=p['price']:
                    raise Rejection('quote_changed_before_submit',initial_c=p['price'],fresh_c=fresh)
                if any(r['ticker']==p['ticker'] and autonomous.position(r) for r in self.api.positions()):
                    raise Rejection('position_changed_before_submit')
                self.scanner.validate_entry(p,m)
        if p['action']=='buy' and fresh>p['price']:raise RuntimeError('Buy price increased; request new proposal')
        if p['action']=='sell' and fresh<p['price']:raise RuntimeError('Sell price decreased; request new proposal')
        if p['action']=='buy':
            if acct['daily_loss']>=500: raise RuntimeError('Daily equity loss cutoff reached ($5); new buys blocked')
            cost=p['qty']*(p['price']+FEE_RESERVE_CENTS)
            if cost>acct['daily_room']:raise RuntimeError('Order exceeds remaining daily loss budget')
            if cost>p['max_cents'] or cost>acct['cash'] or cost>acct['room']:
                raise RuntimeError(f'Insufficient cash or 25% risk room ({dollars(acct["room"])})')
        else:
            matches=[x for x in self.api.positions() if x.get('ticker')==p['ticker']]
            if len(matches)!=1:raise RuntimeError('Position not uniquely identified')
            position=autonomous.position(matches[0])
            if p.get('auto_series') and (abs(position)!=p['qty'] or
                    not self.scanner.profitable(matches[0],p['price'])):
                raise RuntimeError('Position or cost changed')
            if (p['outcome']=='yes' and position<p['qty']) or (p['outcome']=='no' and -position<p['qty']):
                raise RuntimeError('Insufficient matching contracts to sell')
        if p.get('one_live') and (time.time()-p['created']>45 or m.get('ticker')!=p['ticker']
                or fresh!=p['price'] or self.store.get('emergency_stop')):
            return 'Final price or timing check failed. No order sent.'
        if not self.store.claim(pid,p['cid']):return 'This proposal was already processed.'
        # Never retry a network write on timeout; journal preserves unknown state.
        try:
            reply=self.api.live_order(p['ticker'],p['outcome'],p['action'],p['qty'],
                   book_yes_price(p['outcome'],p['price']),p['cid'])
        except Exception as exc:
            self.scanner.mode='off'
            self.store.put('armed',False)
            self.scanner.diag.record('order_result_unknown',ticker=p['ticker'],side=p['outcome'],exc=exc)
            return ('🔴 Order result UNKNOWN. New trading paused. Check actual '
                    'Kalshi orders; never repeat the order blindly.')
        if not isinstance(reply,dict) or not reply.get('order_id') or (
                (p.get('auto_series') or p.get('one_live')) and ('fill_count' not in reply or
                reply.get('client_order_id',p['cid'])!=p['cid'])):
            self.scanner.mode='off'
            self.store.put('armed',False)
            self.scanner.diag.record('order_result_unknown','incomplete_confirmation',p['ticker'],p['outcome'])
            return '🔴 Incomplete order confirmation; trading paused pending manual reconciliation.'
        if p.get('one_live'):
            try:
                fill=D(str(reply['fill_count']))
                if not fill.is_finite() or not 0<=fill<=p['qty']:raise ValueError
            except (ArithmeticError,TypeError,ValueError):
                return 'Fill unknown. Locked. Check Kalshi directly.'
        self.store.confirmed(pid,p['cid'],reply)
        return (f'🔴 LIVE ORDER ACCEPTED: {reply["order_id"]}\n'
                f'Fill count={reply.get("fill_count","?")}, remaining={reply.get("remaining_count","?")}. '
                'Accepted does not always mean filled. Check /orders.')

    def scan_watches(self):
        # User-defined standing limit-order instructions, NOT AI-selected picks.
        if not LIVE or not self.store.get('armed',False) or self.store.unknown():return []
        if not self.watches_enabled:return []
        rules=self.store.get('watches',[])
        messages=[]
        for item in rules:
            if item['state']!='waiting':continue
            if time.time()-item['created']>86400:
                item['state']='expired';continue
            try:
                market=self.api.market(item['ticker'])
                if market.get('status')!='active':continue
                price=quote(market,item['outcome'],'buy')
                if price>item['max_price']:continue
                # Claim the watch before any network write; durable storage
                # prevents repeated trades even if Railway restarts.
                item['state']='triggered';self.store.put('watches',rules)
                proposal=self.propose(item['ticker'],item['outcome'],D(item['budget'])/100)
                pid=proposal.split('PROPOSAL ')[1].split('\n')[0]
                detail,_=self.store.read(pid)
                if detail['price']>item['max_price']:
                    self.store.mark(pid,'rejected')
                    messages.append(f'Watch {item["id"]}: quote moved above approved limit; no trade.')
                    continue
                result=self.approve(pid)
                messages.append(f'🔴 WATCH {item["id"]}: {result}')
            except Exception as exc:
                # No automatic retry once triggered; no hidden repeat orders.
                messages.append(self.scanner.diag.record('watch',ticker=item['ticker'],exc=exc))
                if item['state']=='triggered':
                    self.store.put('armed',False)
                    self.scanner.mode='off'
        self.store.put('watches',rules)
        return messages

    def command(self,text):
        if text.strip().lower()=="/research": return intelligence.summary()
        if text.strip().lower()=="/collectors": return decision.status()
        p=text.strip().split()
        if not p:return 'Send /help'
        cmd=p[0].lower().split('@')[0]
        if cmd=='/paper':
            return self.scanner.universe.paper_report if self.scanner.universe else 'Scanner starting'
        if cmd=='/review':
            return self.scanner.universe.review_report if self.scanner.universe else 'Scanner starting'
        if cmd=='/universe':
            return self.scanner.universe.report if self.scanner.universe else 'Scanner starting'
        if cmd=='/diagnostics':return self.scanner.diag.report()
        if cmd=='/intel':
            if len(p)!=2 or p[1].upper() not in ('BTC','ETH'):
                return 'Use /intel BTC or /intel ETH'
            return autonomous.signals.describe(self.api,'KX'+p[1].upper()+'15M')
        if cmd=='/auto':
            if len(p)==1:return self.scanner.status()
            if len(p)!=2 or p[1] not in ('off','learn','on'):return 'Use /auto off|learn|on'
            if p[1]=='on':self.ready()
            self.store.put('auto_preference',p[1])
            self.scanner.mode=p[1]
            return self.scanner.status()
        if cmd in ('/series','/contract','/audit'):
            if len(p)!=2:return 'Provide an exact series or market ticker'
            return {'/series':contracts.listing,'/contract':contracts.inspect,'/audit':contracts.audit}[cmd](self.api,p[1].upper())
        if cmd=='/forecast':
            if len(p)!=3:return 'Use /forecast SYMBOL THRESHOLD'
            return prediction.report(p[1].upper(),float(p[2]))
        if cmd=='/ngsstatus':return nextgen.status()
        if cmd=='/ngs':return nextgen.player(' '.join(p[1:])) if len(p)>1 else 'Use /ngs FULL PLAYER NAME'
        if cmd=='/help':
            return ('HELIX LIVE /paper /review /universe /diagnostics /intel BTC|ETH /series SERIES /contract TICKER /audit TICKER /forecast SYMBOL THRESHOLD /auto [learn|on|off] /collectors /research /ngsstatus /ngs FULL PLAYER NAME /status /balance /positions /orders /markets TEAM\n'
                    '/arm /stop /stake 2 /risk /buy TICKER yes|no [AMOUNT]\n'
                    '/sell TICKER yes|no COUNT /approve ID /reject ID /reconcile\n'
                    '/watch TICKER yes|no MAX_PRICE_CENTS [BUDGET] /watches')
        if cmd=='/stop':
            self.store.put('emergency_stop',True)
            self.store.put('auto_preference','off')
            self.watches_enabled=False
            self.scanner.mode='off'
            self.store.put('armed',False)
            return '🔴 STOPPED: no new bot orders; current holdings are NOT liquidated.'
        if cmd=='/arm':
            if not LIVE:return 'Set LIVE_TRADING_ENABLED=true in Railway first.'
            if self.store.unknown():return 'Unresolved order; resolve manually first.'
            self.account()
            self.store.put('emergency_stop',False)
            self.store.put('armed',True)
            self.watches_enabled=True
            return '🔴 ARMED for live user-approved orders. /stop to disarm.'
        if cmd=='/status':
            return (f'HELIX {"ARMED" if self.store.get("armed",False) else "PAUSED"}; '
                    f'live enabled={LIVE}; standard stake={self.store.get("stake","2.00")}; '
                    f'risk=25%; auto={self.scanner.mode}; unresolved={self.store.unknown()}')
        if cmd=='/balance':
            a=self.account()
            return (f'Cash {dollars(a["cash"])} | Equity {dollars(a["equity"])}\n'
                    f'25% risk budget {dollars(a["risk"])} | New trade risk room {dollars(a["room"])}\n'
                    f'Net finalized account transfers since baseline {dollars(abs(a["net_transfers"]))} '
                    f'({"in" if a["net_transfers"]>=0 else "out"}).')
        if cmd=='/risk':
            a=self.account();return f'Risk=25%; daily equity loss {dollars(a["daily_loss"])}; daily cutoff $5; remaining entry budget {dollars(a["daily_room"])}.'
        if cmd=='/reconcile':
            unknown=self.store.unknown_ids()
            if not unknown:return 'No unresolved submissions.'
            orders=self.api.orders()
            by_client={x.get('client_order_id'):x for x in orders}
            found=0
            for client_id in unknown:
                if client_id in by_client:
                    self.store.order_reconciled(client_id,by_client[client_id]);found+=1
            return (f'Found and reconciled {found} order(s); unresolved={self.store.unknown()}. '
                    'A missing order remains blocked until verified manually.')
        if cmd=='/positions':
            data=[x for x in self.api.positions() if autonomous.position(x)!=0]
            return '\n'.join(f'{x.get("ticker")} position={autonomous.position(x)}' for x in data[:25]) or 'No positions.'
        if cmd=='/orders':
            return '\n'.join(f'{x.get("ticker")} {x.get("status")} {x.get("order_id")}'
                             for x in self.api.orders()[:15]) or 'No orders.'
        if cmd=='/markets':
            if len(p)<2:return 'Use /markets raiders'
            return '\n'.join(f'{x.get("ticker")} {str(x.get("title",""))[:65]}'
                             for x in self.api.search(' '.join(p[1:]))[:15]) or 'No market found in sampled pages.'
        if cmd=='/watch':
            if len(p) not in (4,5):
                return 'Use /watch EXACT_TICKER yes|no MAX_PRICE_CENTS [BUDGET]'
            ticker,side=p[1].upper(),p[2].lower()
            if not re.fullmatch(r'[A-Z0-9-]{3,120}',ticker) or side not in ('yes','no'):
                raise ValueError('Use an exact market ticker and yes/no')
            price=int(p[3]);budget=cents(p[4] if len(p)==5 else self.store.get('stake','2.00'))
            if not 1<=price<=99 or budget<1:raise ValueError('Invalid price or budget')
            if not LIVE:raise RuntimeError('Live trading not enabled in Railway')
            rules=self.store.get('watches',[])
            if len([r for r in rules if r['state']=='waiting'])>=10:
                raise RuntimeError('Maximum 10 pending watch orders')
            rid=uuid.uuid4().hex[:8]
            rules.append({'id':rid,'ticker':ticker,'outcome':side,'max_price':price,
                          'budget':budget,'state':'waiting','created':time.time()})
            self.store.put('watches',rules)
            return (f'🔴 AUTOMATIC LIVE WATCH {rid}: {ticker} {side.upper()}, '
                    f'up to {price}¢, spend at most {dollars(budget)}. '
                    'One order only when /arm is active; /stop halts scans.')
        if cmd=='/watches':
            rules=self.store.get('watches',[])
            return '\n'.join(f'{r["id"]} {r["ticker"]} {r["outcome"]} <= {r["max_price"]}¢ {r["state"]}'
                             for r in rules[-15:]) or 'No watches.'
        if cmd=='/unwatch':
            if len(p)!=2:return 'Use /unwatch ID'
            rules=self.store.get('watches',[])
            for r in rules:
                if r['id']==p[1] and r['state']=='waiting':r['state']='canceled'
            self.store.put('watches',rules)
            return 'Watch canceled if pending.'
        if cmd=='/stake':
            if len(p)!=2:return 'Use /stake 2'
            v=cents(p[1])
            if v<1 or v>1000000:raise ValueError('Invalid stake')
            self.store.put('stake',p[1]);return f'Standard stake updated to {dollars(v)}.'
        if cmd=='/buy':
            if len(p) not in (3,4):return 'Use /buy EXACT_TICKER yes|no [AMOUNT]'
            return self.propose(p[1].upper(),p[2].lower(),p[3] if len(p)==4 else self.store.get('stake','2.00'))
        if cmd=='/sell':
            if len(p)!=4:return 'Use /sell EXACT_TICKER yes|no CONTRACTS'
            return self.sell_proposal(p[1].upper(),p[2].lower(),int(p[3]))
        if cmd=='/approve':
            if len(p)!=2:return 'Use /approve ID'
            return self.approve(p[1])
        if cmd=='/reject':
            if len(p)!=2:return 'Use /reject ID'
            proposal,status=self.store.read(p[1])
            if not proposal or status!='pending':return 'No pending trade.'
            self.store.mark(p[1],'rejected');return 'Rejected; nothing submitted.'
        return ('No verified sport-specific model is connected. Search with /markets TEAM, '
                'then use /buy EXACT_TICKER yes|no AMOUNT. No market is guessed.')


def telegram(message):
    if not TOKEN or not CHAT:raise RuntimeError('Telegram credentials missing')
    for i in range(0,len(message),3900):
        r=HTTP.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage',
                    json={'chat_id':CHAT,'text':message[i:i+3900]},timeout=15)
        r.raise_for_status()


def updates(offset):
    r=HTTP.get(f'https://api.telegram.org/bot{TOKEN}/getUpdates',
               params={'offset':offset,'timeout':8},timeout=20)
    r.raise_for_status()
    return r.json().get('result',[])


class OneLiveOrder(Helix):
    """Private Telegram confirmation, one durable claim and no automatic trading."""
    PID='helix619-one-live-buy-v1'
    preview=None

    def startup(self):
        self.preview=None
        self.scanner.mode='off'
        self.watches_enabled=False
        self.store.put('armed',False)
        self.store.put('auto_preference','off')
        return 'ONE LIVE BUY ONLY. All automatic orders disabled. '+self.result()

    def result(self):
        p,status=self.store.read(self.PID)
        if not p:
            if self.store.unknown():return 'Unresolved submission. Check /orders before proceeding.'
            if self.store.get('emergency_stop'):return 'Stopped. /resumecheck permits a preview only.'
            return 'Unused. /test2 previews a real order. No buy until confirmation.'
        row=self.store.con.execute('SELECT reply FROM submissions WHERE proposal_id=?',(self.PID,)).fetchone()
        label=f"{p['ticker']} {p['outcome'].upper()} x{p['qty']}"
        if not row or not row[0]:
            return f'LOCKED. {label} submission uncertain or interrupted. Check Kalshi directly. Never retry.'
        reply=json.loads(row[0])
        try:
            filled=D(str(reply.get('fill_count',reply.get('fill_count_fp'))))
            if not filled.is_finite() or not 0<=filled<=p['qty']:raise ValueError
            state='NO FILL' if not filled else ('FILLED' if filled==p['qty'] else 'PARTIAL FILL')
            return (f"LOCKED. {state} {filled}/{p['qty']} | {label} | order {reply['order_id']}. "
                    "Verify actual cost and fees in Kalshi. No more orders.")
        except (ArithmeticError,KeyError,ValueError):
            return f'LOCKED. {label} fill unverified. Check Kalshi directly.'

    def check_access(self):
        if self.store.read(self.PID)[0] or self.store.unknown() or self.store.get('emergency_stop'):
            return self.result()
        if not LIVE:return 'LIVE_TRADING_ENABLED must be true. No order sent.'
        if not str(CHAT).isdigit() or int(CHAT)<=0:return 'Private Telegram chat required.'
        if self.api.base not in ('https://external-api.kalshi.com/trade-api/v2',
                                 'https://api.elections.kalshi.com/trade-api/v2'):
            return 'Production Kalshi endpoint required. No order sent.'
        if DB_PATH=='/data/helix.sqlite3' and not os.path.ismount('/data'):
            return 'Persistent /data mount missing.'
        return None

    def verify(self,r,qty):
        import market_models
        if not 0<=time.time()-r['observed']<=90:return None
        s,t,side=r['series'],r['ticker'],r['side']
        m=self.api.market(t)
        if (m.get('ticker')!=t or m.get('status')!='active' or m.get('result')
                or m.get('event_ticker')!=r['event'] or not t.startswith(s+'-')
                or quote(m,side,'buy')!=r['price']):return None
        meta=self.api.call('GET','series/'+s)['series']
        if meta.get('ticker')!=s or meta.get('fee_multiplier')!=1:return None
        charge=market_models.fee(meta,qty,int(r['price']))
        if charge is None or charge>qty*FEE_RESERVE_CENTS:return None
        ctx=market_models.context(meta,self.scanner.universe.root,time.time())
        ref,proof,digest=market_models.rules(meta,m,ctx)
        if not proof or digest!=r['digest'] or not ref:return None
        if any(x['ticker']==t and autonomous.position(x) for x in self.api.positions()):return None
        if self.store.con.execute("""SELECT 1 FROM submissions s JOIN proposals p ON p.id=s.proposal_id
                    WHERE json_extract(p.v,'$.ticker')=?""",(t,)).fetchone():return None
        book=autonomous.signals.book(self.api,t,side)
        if (book['ask']!=r['price'] or book['depth']<qty or book['spread']>4
                or ref-time.time()<60 or autonomous.history.timestamp(m['close_time'])-time.time()<60):
            return None
        return charge

    def prepare(self):
        self.preview=None
        reason=self.check_access()
        if reason:return reason
        acct=self.account()
        cap=min(200,acct['cash'],acct['room'],acct['daily_room'])
        rows=self.scanner.universe.current[0]
        # This is a manually approved execution test. No autonomous permission is granted.
        choices=sorted((r for r in rows if r['reason'] not in
            ('rules_unverified','schedule_unknown','thin_book','fractional_quote','fee_or_size_unknown')
            and r['fees'] is not None and 0<=time.time()-r['observed']<=45
            and 1<=r['price']<=97 and int(r['price'])==r['price']
            and r['ref'] and r['ref']-time.time()>105 and 0<=r['probability']<=1),
            key=lambda r:(r['probability'],r['net']),reverse=True)
        for r in choices[:6]:
            price=int(r['price'])
            qty=int(cap//(price+FEE_RESERVE_CENTS))
            if qty<1:continue
            try:charge=self.verify(r,qty)
            except (KeyError,ValueError,TypeError,ArithmeticError,requests.RequestException,RuntimeError):continue
            if charge is None or time.time()-r['observed']>45:continue
            code=uuid.uuid4().hex[:8]
            self.preview=(code,time.time(),r,qty)
            return (f"REAL MONEY: ONE BUY | {r['ticker']} {r['side'].upper()}\n"
                    f"{r['rule'][:550]}\n{qty} contracts at {price}¢ limit | estimated fee {charge}¢ | "
                    f"estimated total {dollars(qty*price+charge)} | $2 maximum incl. reserve.\n"
                    f"Research estimate {r['probability']:.1%}, net estimate {r['net']*qty/r['qty']:+.2f}¢. "
                    "Manual execution test outside automated validation. Full stake may be lost. "
                    "No automated sale. Holds to settlement.\n"
                    f"Within 45 seconds send /confirm2 {code} or /stop to cancel.")
        return 'No fresh supported liquid quote within risk limits. No order sent. /test2 for another preview.'

    def confirm(self,code):
        reason=self.check_access()
        if reason:return reason
        preview=self.preview
        self.preview=None
        if not preview or preview[0]!=code or not 0<=time.time()-preview[1]<=45:
            return 'Invalid or expired preview. No order sent. Use /test2.'
        _,created,r,qty=preview
        price=int(r['price'])
        if qty<1 or qty*(price+FEE_RESERVE_CENTS)>200:return 'Budget exceeded. No order sent.'
        if self.verify(r,qty) is None or time.time()-created>45:
            return 'Quote or terms changed. No order sent. Use /test2.'
        p=dict(ticker=r['ticker'],outcome=r['side'],price=price,qty=qty,max_cents=200,
               created=created,cid=str(uuid.uuid4()),action='buy',one_live=True)
        try:self.store.new(self.PID,p)
        except sqlite3.IntegrityError:return self.result()
        self.store.put('armed',True)
        try:
            reply=super().approve(self.PID)
            if self.store.read(self.PID)[1]=='submitted':return self.result()
            return reply+' Test locked. Check /teststatus.'
        finally:
            self.store.put('armed',False)
            self.store.put('emergency_stop',True)

    def command(self,text):
        parts=text.strip().split()
        cmd=parts[0].split('@')[0].lower() if parts else ''
        if cmd=='/stop':
            self.preview=None
            return super().command('/stop')
        if cmd=='/resumecheck' and not self.store.read(self.PID)[0]:
            self.store.put('emergency_stop',False)
            return 'Preview enabled only. No order sent. /test2'
        if cmd in ('/teststatus','/status'):return 'ONE LIVE BUY ONLY. '+self.result()
        if cmd=='/test2' and len(parts)==1:return self.prepare()
        if cmd=='/confirm2' and len(parts)==2:return self.confirm(parts[1])
        if cmd in ('/status','/orders','/balance','/positions','/risk','/reconcile','/universe','/paper','/review','/diagnostics','/intel'):
            return super().command(text)
        return 'Single-order test build. /test2 previews. /teststatus checks fills. /stop cancels. Other trading commands disabled.'


def main():
    if not TOKEN or not CHAT:
        raise RuntimeError('Telegram credentials missing')
    if LIVE and DB_PATH=='/data/helix.sqlite3' and not os.path.ismount('/data'):
        raise RuntimeError('Live bot requires a Railway persistent volume mounted at /data')
    h=OneLiveOrder();offset=h.store.get('offset',0)
    refresh.start(h.scanner,DB_PATH)
    h.scanner.universe=universe619.Universe(DB_PATH,BASE,FEE_RESERVE_CENTS)
    h.scanner.universe.start()
    nextgen.start()
    intelligence.start(Kalshi)
    telegram('HELIX 619 '+h.startup())
    started=int(time.time())
    while True:
        try:
            batch=updates(offset)
            for u in batch:
                offset=max(offset,int(u['update_id'])+1);h.store.put('offset',offset)
                m=u.get('message') or {}
                if str((m.get('chat') or {}).get('id',''))!=str(CHAT):continue
                command=m.get('text','').lower().split('@')[0].strip()
                if int(m.get('date',0))<started and command not in ('/stop','/auto off','/auto learn'):continue
                if command.startswith(('/test2','/confirm2','/resumecheck')):
                    if str((m.get('from') or {}).get('id',''))!=str(CHAT) or (m.get('chat') or {}).get('type')!='private':continue
                    if time.time()-int(m.get('date',0))>45:continue
                try:reply=h.command(m.get('text',''))
                except Exception as e:reply=h.scanner.diag.record('command',exc=e)
                telegram(reply)
        except Exception as e:
            print(f'Telegram polling: {type(e).__name__}',flush=True)
            time.sleep(POLL_SECONDS)
            continue
        if len(batch)>=100:continue
        # One-order build deliberately never schedules orders or watches.
        time.sleep(POLL_SECONDS)

if __name__=='__main__':main()
