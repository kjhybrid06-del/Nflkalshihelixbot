"""Prequential paper learner. Forecast first, update only on public settlement."""
from collections import defaultdict,Counter
from itertools import groupby
from pathlib import Path
import json
import heapq
import math
import time

import history

SEED=Path(__file__).with_name('online-seed.json')


def key(s,side,bucket,variant,active):
    return f'{s}/{side}/{bucket}/{variant}/'+('entry' if active else 'research')


def forecast(state,base,mid):
    # Incumbent, market and recent-frequency experts. All errors use predictions
    # made before the corresponding outcome. Weight updates have bounded impact.
    n,rate,a,b,c=state or (0,mid,0.,0.,0.)
    experts=[base,mid,(rate*min(n,40)+10*mid)/(min(n,40)+10)]
    losses=[a,b,c]
    weights=[math.exp(-6*v) for v in losses]
    mix=sum(w*p for w,p in zip(weights,experts))/sum(weights)
    p=base if n<20 else .65*base+.35*mix
    return p,experts


def update(state,probs,y):
    n,rate,*loss=state or (0,.5,0.,0.,0.)
    step=max(.04,1/(n+1))
    return [n+1,rate+step*(y-rate),
            *[old+step*((p-y)**2-old) for old,p in zip(loss,probs)]]


def bootstrap():
    import backtest
    import signals619
    meta,rows=history.read()
    targets,bars=backtest.load_inputs()
    states={}
    groups=defaultdict(Counter)
    queue=[]
    report=Counter()
    def release(t):
        while queue and queue[0][0]<t:
            _,k,_,experts,y=heapq.heappop(queue)
            states[k]=update(states.get(k),experts,y)
            groups[k].update(n=1,w=y)
    entries=sorted((t,r[1],s,p,r) for r in rows for t,s,p in history.observations(r))
    for t,batch in groupby(entries,key=lambda e:e[0]):
        release(t)
        for _,ticker,side,price,r in batch:
            series=ticker.split('-')[0]
            k=key(series,side,price//5,'spot',True)
            g=groups[k]
            a,b=next((a,b) for ts,a,b in r[-1] if ts==t)
            if None in (a,b) or a<=b:continue
            mid=(a+b)/20000 if side=='yes' else 1-(a+b)/20000
            values=signals619.indicators(bars[signals619.SYMBOLS[series]],t)
            sig=signals619.estimate(values,targets[ticker],r[2]-t,side,g['w'],g['n'],price,(a-b)/100,200//(price+20))
            p,experts=forecast(states.get(k),sig['probability'],mid)
            y=int(r[4]==side)
            if g['n']>=100:
                report['scored']+=1
                report['adaptive_loss']+=(p-y)**2
                report['incumbent_loss']+=(experts[0]-y)**2
                report['market_loss']+=(mid-y)**2
                if min(p,sig['bound'])>=.85 and sig['bound']*100>price+2 and sig['conservative']>0:
                    report['eligible_before_validation']+=1
            heapq.heappush(queue,(r[3],k,ticker,experts,y))
    release(meta['as_of']+1)
    return dict(as_of=meta['as_of'],states=states,
                observations=sum(v[0] for v in states.values()),scored=report['scored'],
                eligible_before_validation=report['eligible_before_validation'],
                brier={k:report[k+'_loss']/report['scored'] for k in ('incumbent','adaptive','market')})


def setup(db,now):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS expert_states(k TEXT PRIMARY KEY,data TEXT);
        CREATE TABLE IF NOT EXISTS sim_meta(key TEXT PRIMARY KEY,v TEXT);
        CREATE TABLE IF NOT EXISTS paper(
        k TEXT,event TEXT,ticker TEXT,seen REAL,due REAL,side TEXT,probs TEXT,p REAL,
        cost REAL,qty INTEGER,choice INTEGER,resolved REAL,y INTEGER,net REAL,
        PRIMARY KEY(k,event));
        CREATE INDEX IF NOT EXISTS paper_due ON paper(resolved,due);
        CREATE INDEX IF NOT EXISTS paper_ticker ON paper(ticker,resolved);
    """)
    if db.execute("SELECT 1 FROM sim_meta WHERE key='warm'").fetchone():return
    warm=json.loads(SEED.read_text())
    if warm['as_of']>now:return
    db.execute('BEGIN IMMEDIATE')
    try:
        db.executemany('INSERT OR IGNORE INTO expert_states VALUES(?,?)',
                       [(k,json.dumps(v)) for k,v in warm['states'].items()])
        db.execute("INSERT INTO sim_meta VALUES('warm',?)",(str(warm['observations']),))
        db.execute('COMMIT')
    except Exception:
        db.execute('ROLLBACK')
        raise


def remember(db,r):
    if r.get('fees') is None or not r.get('experts'):return
    # Separate out-of-window research from actionable-window calibration.
    k=r['learner']
    cost=r['price']*r['qty']+r['fees']+r['slippage']
    db.execute("""INSERT OR IGNORE INTO paper VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,NULL)""",
        (k,r['event'],r['ticker'],r['observed'],r['due'],r['side'],json.dumps(r['experts']),
         r['probability'],cost,r['qty'],int(r['net']>0)))


def resolve(db,ticker,result,t,now):
    owns=not db.in_transaction
    if owns:db.execute('BEGIN IMMEDIATE')
    try:
        rows=db.execute('SELECT k,event,side,probs,cost,qty FROM paper WHERE ticker=? AND seen<? AND resolved IS NULL',
                        (ticker,t)).fetchall()
        for k,event,side,probs,cost,qty in rows:
            if result not in ('yes','no'):
                db.execute('UPDATE paper SET resolved=? WHERE k=? AND event=?',(now,k,event))
                continue
            y=int(result==side)
            old=db.execute('SELECT data FROM expert_states WHERE k=?',(k,)).fetchone()
            new=update(json.loads(old[0]) if old else None,json.loads(probs),y)
            db.execute('INSERT OR REPLACE INTO expert_states VALUES(?,?)',(k,json.dumps(new)))
            db.execute('UPDATE paper SET resolved=?,y=?,net=? WHERE k=? AND event=?',
                       (now,y,qty*100*y-cost,k,event))
        if owns:db.execute('COMMIT')
    except Exception:
        if owns and db.in_transaction:db.rollback()
        raise


def report(db):
    seeded=db.execute("SELECT v FROM sim_meta WHERE key='warm'").fetchone()
    n,pending,loss,choices,net=db.execute("""SELECT count(y),count(*)-count(resolved),avg((p-y)*(p-y)),
            sum(CASE WHEN choice=1 AND y IS NOT NULL THEN 1 ELSE 0 END),
            sum(CASE WHEN choice=1 THEN net ELSE 0 END) FROM paper""").fetchone()
    return (f"Paper only | historical side forecasts {seeded[0] if seeded else 0} | new labels {n}, pending {pending}\n"
            f"Forward Brier {round(loss,5) if loss is not None else 'pending'} | "
            f"positive-EV scenarios {choices or 0} | hypothetical net ${(net or 0)/100:.2f}\n"
            "Independent scenarios include research-only quotes. No account funds used.")


if __name__=='__main__':
    data=bootstrap()
    SEED.write_text(json.dumps(data,sort_keys=True))
    print({k:v for k,v in data.items() if k!='states'})
