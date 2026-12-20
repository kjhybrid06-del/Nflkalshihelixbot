"""Offline diagnostic only. No database, execution client or policy changes."""
from collections import Counter,defaultdict
from itertools import groupby
import heapq
import json
import backtest
import history
import signals619


def compare():
    meta,rows=history.read()
    targets,bars=backtest.load_inputs()
    entries=sorted((t,r[1],s,p,r) for r in rows for t,s,p in history.observations(r))
    groups=defaultdict(Counter)
    pending=[]
    floors=(85,80,75,70,65,60,55,50,40,30,20,10,0)
    results={x:dict(confidence=0,after_price=0,after_cost=0) for x in floors}
    best=None
    for ts,batch in groupby(entries,key=lambda e:e[0]):
        while pending and pending[0][0]<ts:
            _,key,win=heapq.heappop(pending)
            groups[key].update(n=1,w=win)
        for _,ticker,side,price,r in batch:
            key=ticker.split('-')[0],side,price//5
            n,w=groups[key]['n'],groups[key]['w']
            heapq.heappush(pending,(r[3],key,int(r[4]==side)))
            if n<100:continue
            ask,bid=next((a,b) for t,a,b in r[-1] if t==ts)
            if None in (ask,bid) or ask<=bid:continue
            symbol=signals619.SYMBOLS[key[0]]
            qty=200//(price+20)
            v=signals619.indicators(bars[symbol],ts)
            sig=signals619.estimate(v,targets[ticker],r[2]-ts,side,w,n,price,(ask-bid)/100,qty)
            confidence=min(sig['probability'],sig['bound'])*100
            price_ok=sig['bound']*100>price+2
            net_ok=sig['conservative']>0
            if price_ok and net_ok:best=max(best or 0,confidence)
            for floor,d in results.items():
                if confidence>=floor:
                    d['confidence']+=1
                    if price_ok:
                        d['after_price']+=1
                        if net_ok:d['after_cost']+=1
    return dict(as_of=meta['as_of'],contracts=len(rows),best_eligible_confidence_percent=best,
                counts=results)


if __name__=='__main__':
    print(json.dumps(compare(),indent=2))
