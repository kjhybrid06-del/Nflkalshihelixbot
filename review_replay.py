"""Diagnostic-only replay of the incremental 75–85% band. Never populates live reviews."""
from collections import Counter,defaultdict
from itertools import groupby
import heapq
import json

import backtest
import history
import signals619
from evidence619 import WEEK,PERIOD,assess


def replay():
    meta,rows=history.read()
    targets,bars=backtest.load_inputs()
    entries=sorted((t,r[1],s,p,r) for r in rows for t,s,p in history.observations(r))
    groups=defaultdict(Counter)
    pending=[]
    diagnostics=Counter()
    periods=defaultdict(lambda:defaultdict(list))
    anchor=meta['as_of']-6*PERIOD
    for ts,batch in groupby(entries,key=lambda e:e[0]):
        while pending and pending[0][0]<ts:
            _,key,win=heapq.heappop(pending)
            groups[key].update(n=1,w=win)
        for _,ticker,side,price,r in batch:
            key=ticker.split('-')[0],side,price//5
            n,w=groups[key]['n'],groups[key]['w']
            outcome=int(r[4]==side)
            heapq.heappush(pending,(r[3],key,outcome))
            if n<100:continue
            ask,bid=next((a,b) for t,a,b in r[-1] if t==ts)
            if None in (ask,bid) or ask<=bid:continue
            symbol=signals619.SYMBOLS[key[0]]
            qty=200//(price+20)
            v=signals619.indicators(bars[symbol],ts)
            sig=signals619.estimate(v,targets[ticker],r[2]-ts,side,w,n,price,(ask-bid)/100,qty)
            p=sig['probability']
            confidence=min(p,sig['bound'])
            if sig['allowed']:diagnostics['base_85']+=1
            if not .75<=confidence<.85:continue
            diagnostics['band']+=1
            if sig['bound']*100<=price+2 or sig['conservative']<=0:continue
            diagnostics['incremental']+=1
            if ts<anchor:continue
            index=int((ts-anchor)//PERIOD)
            end=anchor+(index+1)*PERIOD
            y=outcome if r[3]<end else 0
            pnl=qty*(100*y-price)-sig['fees']-sig['slippage']
            mid=(ask+bid)/200 if side=='yes' else 1-(ask+bid)/200
            periods[index][key].append((int(ts>=end-WEEK),y,pnl,(p-y)**2,(mid-y)**2))
    return dict(as_of=meta['as_of'],contracts=len(rows),unchanged_85_eligible=diagnostics['base_85'],
        incremental_band=diagnostics['band'],incremental_after_costs=diagnostics['incremental'],
        windows=[dict(end=anchor+(i+1)*PERIOD,eligible=sum(map(len,periods[i].values())),
                      passed=sum(assess(a) for a in periods[i].values())) for i in range(6)])


if __name__=='__main__':
    print(json.dumps(replay(),indent=2))
