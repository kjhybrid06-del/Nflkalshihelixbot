"""Rebuild the public spot and target archive for the bundled historical window."""
import concurrent.futures
import datetime as dt
import gzip
import json
from pathlib import Path
import threading
import time

import requests
import history
import refresh

URL = 'https://api.exchange.coinbase.com/products/'
CACHE = Path('.market-cache')
LOCAL = threading.local()


def iso(t):
    return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()


def candles(task):
    symbol,t = task
    path = CACHE/f'{symbol}-{t}'
    if not path.exists():
        if not hasattr(LOCAL,'session'):
            LOCAL.session = requests.Session()
        for i in range(7):
            try:
                time.sleep(.45)
                r = LOCAL.session.get(URL+symbol+'-USD/candles',params={
                    'granularity':60,'start':iso(t),'end':iso(t+298*60)},timeout=25)
                r.raise_for_status()
                data = r.json()
                if not data:
                    raise ValueError('Empty bars')
                path.write_text(json.dumps(data))
                break
            except (requests.RequestException, ValueError):
                if i==6:
                    raise
                time.sleep(2**i)
    return symbol,json.loads(path.read_text())


def main():
    CACHE.mkdir(exist_ok=True)
    meta,rows = history.read()
    start = min(r[2] for r in rows)-7200
    stop = max(r[2] for r in rows)
    wanted = {r[1] for r in rows}
    targets = {}
    api = refresh.Public()
    for series in history.ASSETS:
        for m in refresh.markets(api,series,meta['as_of']-90*86400,meta['as_of']):
            if m['ticker'] in wanted and m['strike_type']=='greater_or_equal' and m.get('floor_strike'):
                targets[m['ticker']] = m['floor_strike']
    print('targets',len(targets),flush=True)
    (CACHE/'targets').write_text(json.dumps(targets))
    tasks = [(s,t) for t in range(start,stop,298*60) for s in ('BTC','ETH')]
    bars = {'BTC':{},'ETH':{}}
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for i,(symbol,data) in enumerate(pool.map(candles,tasks)):
            for t,_,_,_,price,volume in data:
                if start <= t < stop:
                    bars[symbol][t+60] = [price,volume]
            if i%100==0:
                print(i,len(tasks),flush=True)
    with gzip.open('spot90.json.gz','wt') as f:
        json.dump(dict(targets=targets,bars=bars),f,separators=(',',':'),sort_keys=True)
    print({k:len(v) for k,v in bars.items()})

if __name__=='__main__':
    main()
