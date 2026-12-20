"""Production gates and reporting. Only the main thread owns the trading journal."""
import csv,datetime as dt,json,queue,threading,time
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import Counter
import autonomous
import market_models

CT=ZoneInfo('America/Chicago')
def certified(r,base,action,now):
    if not r or not r.get('eligible') or r['threshold']!=.85:return False
    if r['category']=='NFL props' and not r.get('official_active_verified'):return False
    if min(r['n'],r['test_n'])<100 or min(r['probability'],r['bound'])<.85:return False
    if not (r['conservative']>0 and r['qty']>=1 and r['fees']>=0 and
            r['qty']*r['price']+r['fees']<=200):return False
    # Approved entries retain their exit authority through the position lifetime.
    return (r.get('forward_pass') is True and r.get('learn') is True
            and r.get('trial')==85 and action in ('buy','sell')
            and r.get('model') in ('spot','archive'))

def reserve(now):
    # One stake per later Sunday window, one for other markets.
    return 200*(1+sum(now.weekday()==6 and now.hour<h for h in (12,15,19)))

def protect(h,p):
    db=h.store.con
    if h.store.get('emergency_stop') or not p.get('auto_series'):raise RuntimeError('No autonomous authority')
    if p['action']=='buy':
        r=p['signal']
        if not certified(r,h.api.base,'buy',time.time()):raise RuntimeError('Independent validation missing')
        if db.execute("""SELECT 1 FROM proposals p JOIN submissions s ON s.proposal_id=p.id
          WHERE json_extract(p.v,'$.action')='buy' AND (json_extract(p.v,'$.ticker')=? OR
          json_extract(p.v,'$.signal.event')=?)""",(p['ticker'],r['event'])).fetchone():
            raise RuntimeError('Prior event submission')
        if p['max_cents']!=200 or p['qty']!=r['qty']:raise RuntimeError('Stake mismatch')
    else:
        r=entry(db,p['ticker'])
        if not certified(r,h.api.base,'sell',time.time()):raise RuntimeError('Exit audit missing')
        book=autonomous.signals.book(h.api,p['ticker'],p['outcome'])
        if book['bid']<p['price'] or book['bid_depth']<p['qty']:raise RuntimeError('Insufficient exit bid')

def entry(db,ticker):
    row=db.execute("""SELECT p.v FROM proposals p JOIN submissions s ON p.id=s.proposal_id
      WHERE json_extract(p.v,'$.ticker')=? AND json_extract(p.v,'$.action')='buy'
      AND s.status='accepted'""",(ticker,)).fetchone()
    return json.loads(row[0]).get('signal') if row else None

def reconcile(h):
    unknown=h.store.unknown_ids()
    if not unknown:return 'No unresolved submissions.'
    orders=h.api.orders()
    for cid in unknown:
        match=[o for o in orders if o.get('client_order_id')==cid]
        if len(match)!=1:continue
        o=match[0]
        pid=h.store.con.execute('SELECT proposal_id FROM submissions WHERE client_id=?',(cid,)).fetchone()[0]
        p,_=h.store.read(pid)
        if (o.get('status') not in ('executed','canceled') or not o.get('order_id')
            or o.get('ticker')!=p['ticker'] or D(o.get('remaining_count_fp','1'))!=0
            or not 0<=D(o.get('fill_count_fp','-1'))<=p['qty']):continue
        h.store.confirmed(pid,cid,dict(o,fill_count=o['fill_count_fp'],remaining_count='0'))
    return f'Unresolved submissions {h.store.unknown()}. Verify fills before resuming.'

def sunday(now):
    if now.date()!=dt.date(2026,12,20):return ''
    groups={}
    with Path(__file__).with_name('sunday.csv').open() as f:
        for r in csv.DictReader(f):
            if r['central']<=now.strftime('%H:%M') or r['injury'].lower() in ('out','doubtful'):continue
            names=groups.setdefault(r['window'],{})
            if len(names)<10:names.setdefault(r['player'],r['central']+' '+r['player'])
    return '\n'.join(k+' CT research only • '+', '.join(v.values()) for k,v in groups.items())

def snapshot(h):
    a=h.account()
    rows=h.api.positions()
    opened=[x for x in rows if autonomous.position(x)]
    basis=sum(abs(D(x['market_exposure_dollars'])) for x in opened)
    fees=sum((D(x['fees_paid_dollars']) for x in rows),D(0))
    realized=sum((D(x['realized_pnl_dollars']) for x in rows),D(0))-fees
    return (f"Cash ${a['cash']/100:.2f}, equity ${a['equity']/100:.2f}, open {len(opened)}\n"
            f"Positions returned by Kalshi • realized less fees ${realized:.2f}, fees ${fees:.2f}, "
            f"unrealized before fees ${D(a['equity']-a['cash'])/100-basis:.2f}")

def morning(h,now):
    if now.hour<7 or h.store.get('morning')==str(now.date()):return
    start=h.store.get('initial_cash')
    try:account=snapshot(h)
    except Exception as exc:account='Account unavailable '+type(exc).__name__
    count=h.store.con.execute("""SELECT count(*) FROM submissions WHERE status='accepted'
       AND CAST(json_extract(reply,'$.fill_count') AS REAL)>0""").fetchone()[0]
    wins,losses=h.store.get('outcomes',[0,0])
    return (f"HELIX • {now.date()} Central • starting cash {start or 'unknown'}\n{account}\n"
      f"Journal filled orders {count}, observed winning/losing binary settlements {wins}/{losses}\n"
      +h.store.get('fill_accuracy','Filled forecasts pending')+'\n'+sunday(now)+'\n'+h.scanner.universe.paper_report+'\n'+h.scanner.universe.report)

def settlements(h):
    known=h.store.get('settled_ids',[])
    wins,losses=h.store.get('outcomes',[0,0])
    notes=[]
    db=h.store.con
    db.execute("""CREATE TABLE IF NOT EXISTS live_forecast_results(
        ticker TEXT PRIMARY KEY, side TEXT, probability REAL, outcome INTEGER, settled TEXT)""")
    for x in h.api.page('portfolio/settlements','settlements'):
        t=x['ticker']
        if x.get('market_result') in ('yes','no'):
            db.execute('''INSERT OR IGNORE INTO live_forecast_results
              SELECT ?, json_extract(p.v,'$.outcome'), json_extract(p.v,'$.signal.probability'),
              json_extract(p.v,'$.outcome')=?, ? FROM proposals p JOIN submissions s ON p.id=s.proposal_id
              WHERE s.status='accepted' AND CAST(json_extract(s.reply,'$.fill_count') AS REAL)>0
              AND json_extract(p.v,'$.ticker')=? AND json_extract(p.v,'$.action')='buy'
              AND json_extract(p.v,'$.signal.probability') IS NOT NULL
              AND json_extract(p.v,'$.created') < strftime('%s',?) + 0''',
              (t,x['market_result'],x.get('settled_time'),t,x.get('settled_time')))
        if t in known:continue
        known.append(t)
        side=x['market_result']
        if side in ('yes','no'):
            yes,no=D(x['yes_count_fp']),D(x['no_count_fp'])
            if yes!=no:
                hit=(yes>no)==(side=='yes')
                wins+=int(hit);losses+=int(not hit)
        notes.append(f"Settled {t} • {side} • gross revenue {x['revenue']}¢")
    n,hits,err=db.execute('SELECT count(*),sum(outcome),avg((probability-outcome)*(probability-outcome)) FROM live_forecast_results').fetchone()
    h.store.put('fill_accuracy',f'Filled entry forecasts {hits}/{n} correct, Brier {err:.4f}' if n else 'Filled entry forecasts awaiting settlements')
    if h.store.get('settled_ids') is None:notes=[]
    h.store.put('settled_ids',known);h.store.put('outcomes',[wins,losses])
    return notes

def poll(fetch,offset,inbox,ack):
    while True:
        try:
            batch=fetch(offset)
            inbox.put((time.time(),batch))
            if batch:
                ack.wait()
                ack.clear()
                offset=max(int(x['update_id']) for x in batch)+1
            else:time.sleep(.3)
        except Exception:
            inbox.put((0,[]));time.sleep(5)
