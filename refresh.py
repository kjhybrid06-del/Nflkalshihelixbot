"""Read-only public Kalshi history refresh. No account credentials or order methods."""
import gzip
import json
import os
import time
import tempfile
from pathlib import Path

import requests
import history

DEFAULT = 'https://external-api.kalshi.com/trade-api/v2'


class Public:
    def __init__(self):
        self.base = os.getenv('KALSHI_BASE_URL',DEFAULT).rstrip('/')
        self.session = requests.Session()

    def get(self,path,**params):
        for attempt in range(7):
            try:
                r = self.session.get(self.base+'/'+path,params=params,timeout=25)
                if r.status_code==429 or r.status_code>=500:
                    if attempt<6:
                        delay = int(r.headers.get('Retry-After','0'))
                        time.sleep(max(delay,2**attempt))
                        continue
                r.raise_for_status()
                return r.json()
            except (requests.Timeout,requests.ConnectionError):
                if attempt==6:
                    raise
                time.sleep(2**attempt)


def verify_fees(api,series,start,end):
    data = api.get('series/'+series)['series']
    changes = api.get('series/fee_changes',series_ticker=series,
                      show_historical='true')['series_fee_change_arr']
    if (data['ticker']!=series or data['fee_type']!='quadratic' or data['fee_multiplier']!=1
            or any(history.timestamp(c['scheduled_ts'])>=start for c in changes)):
        raise ValueError('Fee schedule needs review before replay')


def markets(api,series,start,end):
    for endpoint in ('markets','historical/markets'):
        query = dict(limit=1000,series_ticker=series)
        if endpoint=='markets':
            query['status']='settled'
        cursors=set()
        while True:
            page = api.get(endpoint,**query)
            for m in page['markets']:
                if (m.get('settlement_ts') and m.get('result') in ('yes','no')
                        and start<=history.timestamp(m['settlement_ts'])<=end):
                    yield m
            cursor=page.get('cursor')
            if not cursor:
                break
            if cursor in cursors:
                raise ValueError('Repeated pagination cursor')
            cursors.add(cursor)
            query['cursor']=cursor
            if page['markets'] and all(history.timestamp(m['close_time'])<start-7*history.DAY
                                       for m in page['markets']):
                break


def batches(markets):
    group=[]
    for m in sorted(markets,key=lambda m:m['close_time']):
        t=int(history.timestamp(m['close_time']))
        if group and (len(group)>=100 or ((t-first+300)//60+1)*(len(group)+1)>9900):
            yield group
            group=[]
        if not group:
            first=t
        group.append(m)
    if group:
        yield group


def quotes(api,group):
    times=[int(history.timestamp(m['close_time'])) for m in group]
    reply=api.get('markets/candlesticks',market_tickers=','.join(m['ticker'] for m in group),
                  start_ts=min(times)-360,end_ts=max(times)-60,period_interval=1)
    mapped={d['market_ticker']:d['candlesticks'] for d in reply['markets']}
    for m,t in zip(group,times):
        ticker=m['ticker']
        bars=mapped.get(ticker)
        if not bars:
            time.sleep(.25)
            d=api.get('historical/markets/'+ticker+'/candlesticks',
                      start_ts=t-360,end_ts=t-60,period_interval=1)
            if d['ticker']!=ticker:
                raise ValueError('Candle ticker mismatch')
            bars=d['candlesticks']
        yield history.normalize(m,bars)


def save(path,end,rows):
    rows=sorted(rows,key=lambda r:(r[2],r[0]))
    with gzip.open(path,'wt') as f:
        print(json.dumps(dict(events=len(rows),as_of=end,fee_multiplier=1,fee_type='quadratic')),file=f)
        for row in rows:
            print(json.dumps(row,separators=(',',':')),file=f)
    history.read(path)


def download(api,path,progress=print,previous=history.SNAPSHOT):
    end=int(time.time())
    start=end-90*history.DAY
    existing={}
    if previous.exists():
        _,prior=history.read(previous)
        existing={r[1]:r for r in prior if r[-1]}
    pending={}
    rows={}
    for series in history.ASSETS:
        progress('Fetching '+series+' settlements')
        verify_fees(api,series,start,end)
        found=False
        for m in markets(api,series,start,end):
            found=True
            ticker=m['ticker']
            fingerprint=history.normalize(m,[])[:5]
            if ticker in rows and rows[ticker][:5]!=fingerprint:
                raise ValueError('Conflicting cached market')
            if ticker in pending and history.normalize(pending[ticker],[])[:5]!=fingerprint:
                raise ValueError('Conflicting market metadata')
            if ticker in existing and existing[ticker][:5]==fingerprint:
                rows[ticker]=existing[ticker]
            else:
                pending[ticker]=m
        if not found:
            raise ValueError('No settlements for '+series)
    total=len(rows)+len(pending)
    for group in batches(pending.values()):
        progress(f'Quotes {len(rows)}/{total}')
        for row in quotes(api,group):
            rows[row[1]]=row
        time.sleep(.25)
    save(path,end,rows.values())
    progress(f'Quotes complete {len(rows)}/{total}')


if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir=history.SNAPSHOT.parent) as folder:
        target=Path(folder)/history.SNAPSHOT.name
        download(Public(),target)
        target.replace(history.SNAPSHOT)


def start(scanner,db_path):
    """Seed synchronously, then refresh a local cache without blocking Telegram."""
    import sqlite3
    import threading
    cache=Path(db_path).with_name('helix-history.jsonl.gz')
    source=history.SNAPSHOT
    if cache.is_file():
        try:
            if history.read(cache)[0]['as_of']>history.read(source)[0]['as_of']:
                source=cache
        except (ValueError,OSError,EOFError):
            pass
    scanner.progress=history.seed(scanner.db,source)
    scanner.mode='learn'
    last=history.read(source)[0]['as_of']

    def update(message):
        scanner.progress=message

    def run():
        nonlocal source,last
        while True:
            time.sleep(max(1,min(21600,last+21600-time.time())))
            if time.time()-last<21600:
                continue
            try:
                with tempfile.TemporaryDirectory(dir=cache.parent) as folder:
                    target=Path(folder)/cache.name
                    download(Public(),target,update,source)
                    db=sqlite3.connect(db_path,timeout=30,isolation_level=None)
                    try:
                        message=history.seed(db,target)
                    finally:
                        db.close()
                    target.replace(cache)
                    source=cache
                    last=history.read(source)[0]['as_of']
                    update(message)
            except Exception as exc:
                update(f'History refresh failed ({type(exc).__name__}), retry in 30 minutes')
                time.sleep(1800)
    threading.Thread(target=run,name='kalshi-history',daemon=True).start()
