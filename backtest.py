"""Offline walk-forward simulation. No trading client, DB, or live calibration state."""
from collections import Counter, defaultdict
from itertools import groupby
import heapq
import json
import datetime as dt

import decision
import signals619 as signals
import gzip
from pathlib import Path
import history
from prediction import lower


def fee(qty, cents):
    # ceil(0.07 * contracts * P * (1-P) dollars), rounded up to a cent per order
    return (7*qty*cents*(100-cents)+9999)//10000


def exit_at(row, side, entry_ts, qty, cost, take_profit):
    if take_profit:
        for t,ask,bid in row[-1]:
            if t <= entry_ts or t >= row[2]:
                continue
            raw = bid if side=='yes' else (10000-ask if ask is not None else None)
            if raw and raw<10000 and raw%100==0:
                price = raw//100
                if qty*(price-2) >= cost+1:
                    return t,qty*price-fee(qty,price),fee(qty,price)
    return row[3],int(row[4]==side)*qty*100,0


def load_inputs():
    with gzip.open(Path(__file__).with_name('spot90.json.gz'),'rt') as f:
        data=json.load(f)
    return data['targets'],{s:{int(t):v for t,v in b.items()} for s,b in data['bars'].items()}


def replay(rows, take_profit=True, bankroll=10000, inputs=None):
    # At equal timestamps, rank all candidates on exactly the same prior evidence.
    entries = sorted((t,r[1],s,p,r) for r in rows for t,s,p in history.observations(r))
    groups = defaultdict(Counter)
    cache = {}
    pending, payments, trades = [],[],[]
    used = set()
    diag = Counter(observations=0,sample_ready=0,wilson_ready=0,qualified=0)
    scores = defaultdict(Counter)
    cash = anchor = bankroll
    day = None
    halt = False
    for ts, batch in groupby(entries,key=lambda x:x[0]):
        while pending and pending[0][0] < ts:
            _,key,win = heapq.heappop(pending)
            groups[key].update(n=1,wins=win)
        while payments and payments[0][0] < ts:
            cash += heapq.heappop(payments)[1]
        if day != ts//86400:
            day,anchor,halt = ts//86400,cash,False
        if anchor-cash>=500:
            halt = True
        ranked = []
        for _,ticker,side,price,row in batch:
            key = (ticker.split('-')[0],side,price//5)
            g = groups[key]
            n,w = g['n'],g['wins']
            diag['observations']+=1
            # Score forecasts only for reporting. These accumulators never enter the gate.
            if n>=100:
                stats = scores[key[0]]
                outcome = int(side==row[4])
                stats['n'] += 1
                stats['squared_error'] += (w/n-outcome)**2
                stats['ask_squared_error'] += (price/100-outcome)**2
                diag['sample_ready']+=1
                if lower(w,n)>=.85:
                    diag['wilson_ready']+=1
                    stats['wilson_ready'] += 1
                    stats['wilson_wins'] += outcome
                    # One-contract quoted cost diagnostic, never an order.
                    stats['ask_cents'] += price
                    stats['taker_fee_cents'] += fee(1,price)
            bound = decision.gate(w,n,price,fee=2)
            score = (bound or 0)*100-price-2
            slip = 0
            if inputs is not None and n>=100:
                targets,bars = inputs
                symbol = signals.SYMBOLS[key[0]]
                ask,bid = next((a,b) for t,a,b in row[-1] if t==ts)
                if ticker not in targets or None in (ask,bid) or ask<=bid:
                    diag['missing_market']+=1
                    bound=None
                else:
                    try:
                        if (symbol,ts) not in cache:
                            cache[symbol,ts]=signals.indicators(bars[symbol],ts)
                        values=cache[symbol,ts]
                    except ValueError:
                        diag['missing_bars']+=1
                        bound=None
                    else:
                        sig=signals.estimate(values,targets[ticker],row[2]-ts,side,w,n,price,
                                             (ask-bid)/100,200//(price+20))
                        stats['overlay_n']+=1
                        stats['overlay_error']+=(sig['probability']-outcome)**2
                        stats['matched_error']+=(w/n-outcome)**2
                        score=sig['conservative']
                        slip=sig['slippage']
                        if not sig['allowed']:
                            bound=None
            if bound:
                diag['qualified']+=1
                ranked.append((score,ticker,side,price,bound,n,row,slip))
            heapq.heappush(pending,(row[3],key,int(side==row[4])))
        for _,ticker,side,price,bound,n,row,slip in sorted(ranked,reverse=True):
            qty = 200//(price+20)
            reserved = qty*(price+20)
            # Serialize positions so unobserved marks or proceeds cannot finance another entry.
            if (payments or halt or ticker in used or not qty or
                    reserved>min(cash,cash//4,cash-anchor+cash//4,500-max(0,anchor-cash))):
                continue
            used.add(ticker)
            entry_fee = fee(qty,price)
            cost = qty*price+entry_fee
            cash -= cost+slip
            end,received,exit_fee = exit_at(row,side,ts,qty,cost,take_profit)
            heapq.heappush(payments,(end,received))
            trades.append(dict(ticker=ticker,side=side,ts=ts,ask_cents=price,qty=qty,
                lower_bound=bound,n=n,exit_ts=end,net_cents=received-cost-slip,slippage_cents=slip,
                fees_cents=entry_fee+exit_fee,settlement=row[4]))
            break
    metrics = {}
    for series,stats in scores.items():
        n = stats['n']
        metrics[series] = dict(scored_sides=n,brier=round(stats['squared_error']/n,6),
            ask_brier=round(stats['ask_squared_error']/n,6),
            wilson_ready_sides=stats['wilson_ready'],wins=stats['wilson_wins'],
            sum_one_contract_asks_cents=stats['ask_cents'],
            sum_one_contract_fees_cents=stats['taker_fee_cents'])
        if stats['overlay_n']:
            metrics[series].update(matched_count=stats['overlay_n'],
                 overlay_brier=round(stats['overlay_error']/stats['overlay_n'],6),
                 matched_baseline_brier=round(stats['matched_error']/stats['overlay_n'],6))
    value=peak=bankroll
    drawdown=0
    for trade in trades:
        value+=trade['net_cents']
        peak=max(peak,value)
        drawdown=max(drawdown,peak-value)
    return dict(counts=dict(diag),diagnostics=metrics,trade_count=len(trades),
                win_rate=sum(t['net_cents']>0 for t in trades)/len(trades) if trades else None,
                max_realized_drawdown_cents=drawdown,
                slippage_cents=sum(t['slippage_cents'] for t in trades),trades=trades,net_cents=sum(t['net_cents'] for t in trades),
                fees_cents=sum(t['fees_cents'] for t in trades),initial_cents=bankroll)


def report():
    meta,rows = history.read()
    if (meta['fee_type'],meta['fee_multiplier']) != ('quadratic',1):
        raise ValueError('Unsupported historical fees')
    return dict(as_of_utc=dt.datetime.fromtimestamp(meta['as_of'],dt.timezone.utc).isoformat(),
        contracts=dict(Counter(r[0].split('-')[0] for r in rows)),
        with_quotes=sum(bool(r[-1]) for r in rows),
        with_whole_cent_entries=sum(bool(list(history.observations(r))) for r in rows),
        profit_taking=replay(rows),hold_to_settlement=replay(rows,False),
        advanced=replay(rows,inputs=load_inputs()))


if __name__ == '__main__':
    print(json.dumps(report(),indent=2))
