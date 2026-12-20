"""Historical inputs shared by offline replay and the SQLite seed loader."""
import datetime as dt
import gzip
import json
import re
import time
from decimal import Decimal
from pathlib import Path

SNAPSHOT = Path(__file__).with_name('kalshi90.jsonl.gz')
ASSETS = ('KXBTC15M', 'KXETH15M')
DAY = 86400


def timestamp(value):
    t = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('Timezone required')
    return t.timestamp()


def normalize(m, candles):
    """Store actual YES ask/bid in 1/10000 dollar units at completed minute ends."""
    event, ticker = m['event_ticker'], m['ticker']
    series = event.split('-')[0]
    opened, close, settled = map(timestamp, (m['open_time'], m['close_time'], m['settlement_ts']))
    if (series not in ASSETS or not ticker.startswith(event+'-')
            or not re.fullmatch('[A-Z0-9-]+',ticker) or m['result'] not in ('yes','no')
            or close-opened != 900 or close > settled or close != int(close)):
        raise ValueError('Invalid market '+ticker)
    quotes = {}
    for c in candles:
        t = c['end_period_ts']
        if not (opened < t < close and close-t in (300,240,180,120,60)):
            continue
        pair = []
        for name in ('yes_ask','yes_bid'):
            obj = c.get(name) or {}
            raw = obj.get('close_dollars',obj.get('close'))
            if raw is None:
                pair.append(None)
                continue
            value = Decimal(str(raw))*10000
            if not 0 <= value <= 10000 or value != int(value):
                raise ValueError('Invalid quote')
            pair.append(int(value))
        if None not in pair and pair[0] < pair[1]:
            continue
        if t in quotes and quotes[t] != pair:
            raise ValueError('Conflicting candles')
        quotes[t] = pair
    return [event,ticker,int(close),settled,m['result'],sorted([t,*p] for t,p in quotes.items())]


def read(path=SNAPSHOT):
    seen = {}
    with gzip.open(path,'rt') as f:
        meta = json.loads(next(f))
        for line in f:
            row = json.loads(line)
            event,ticker,close,settled,result,quotes = row
            if (event.split('-')[0] not in ASSETS or not ticker.startswith(event+'-')
                    or result not in ('yes','no') or close > settled
                    or not meta['as_of']-90*DAY <= settled <= meta['as_of']
                    or any(close-t not in (300,240,180,120,60) for t,_,_ in quotes)
                    or any(p is not None and (type(p)!=int or not 0<=p<=10000)
                           for _,a,b in quotes for p in (a,b))
                    or [q[0] for q in quotes]!=sorted(set(q[0] for q in quotes))):
                raise ValueError('Invalid historical row')
            if event in seen and seen[event]!=row:
                raise ValueError('Conflicting event')
            seen[event]=row
    if len(seen)!=meta['events']:
        raise ValueError('Incomplete history')
    return meta,list(seen.values())


def observations(row):
    event,ticker,close,settled,result,quotes = row
    for side in ('yes','no'):
        for t,ask,bid in quotes:
            if not close-300 <= t <= close-120 or t >= settled:
                continue
            raw = ask if side=='yes' else (10000-bid if bid is not None else None)
            if raw and raw<10000 and raw%100==0:
                yield t,side,raw//100
                break


def seed(db,path=SNAPSHOT,now=None):
    now = time.time() if now is None else now
    meta,rows = read(path)
    events = used = inserted = 0
    db.execute('BEGIN IMMEDIATE')
    try:
        for row in rows:
            event,ticker,close,settled,result,_ = row
            if not now-90*DAY <= settled < now:
                continue
            events += 1
            for t,side,price in observations(row):
                used += 1
                inserted += db.execute('INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,?)',
                    (event,side,ticker,event.split('-')[0],price//5,settled,int(side==result))).rowcount
            # A live tick may have a whole-cent quote missing from all minute closes.
            # Retain its original bucket and settle it even in that case.
            db.execute('UPDATE samples SET win=(side=?) WHERE event=? AND ticker=? AND win IS NULL',
                       (result,event,ticker))
        db.execute('COMMIT')
    except Exception:
        db.execute('ROLLBACK')
        raise
    return (f"Snapshot {dt.datetime.fromtimestamp(meta['as_of'],dt.timezone.utc):%Y-%m-%d %H:%M} UTC | "
            f"{events}/{meta['events']} contracts in window | {used} eligible sides | {inserted} new")
