"""Read-only exact contract discovery and settlement inspection."""
import re
from decimal import Decimal, InvalidOperation

def series_markets(api, series):
    if not re.fullmatch(r'[A-Z0-9-]{2,100}',series): raise ValueError('Invalid series ticker')
    cursor=None; seen=set(); rows=[]
    for _ in range(20):
        q={'series_ticker':series,'status':'open','limit':100}
        if cursor:q['cursor']=cursor
        data=api.call('GET','markets',params=q)
        for m in data['markets']:
            ticker=m.get('ticker','')
            if ticker.startswith(series+'-') and ticker not in seen:
                rows.append(m);seen.add(ticker)
        cursor=data.get('cursor')
        if not cursor:return rows,True
    return rows,False

def listing(api,series):
    rows,complete=series_markets(api,series)
    return f'{series}: {len(rows)} open contracts; pagination '+('complete' if complete else 'capped')+'\n'+'\n'.join(f"{m['ticker']} | {m.get('title','')}" for m in rows[:10])

def inspect(api,ticker):
    if not re.fullmatch(r'[A-Z0-9-]{3,120}',ticker):raise ValueError('Invalid market ticker')
    m=api.market(ticker)
    if m.get('ticker')!=ticker:raise ValueError('Ticker mismatch')
    fields=('title','status','close_time','expected_expiration_time','expiration_time','strike_type','floor_strike','cap_strike','yes_ask_dollars','no_ask_dollars','rules_primary','rules_secondary')
    lines=[ticker]+[f'{k}: {m.get(k) if m.get(k) is not None else "unavailable"}' for k in fields]
    return ('\n'.join(lines))[:3400]+'\nSettlement source and model equivalence not verified. No order placed.'

def audit(api,ticker):
    m=api.market(ticker)
    if m.get('ticker')!=ticker:raise ValueError('Ticker mismatch')
    missing=[k for k in ('rules_primary','close_time','status') if not m.get(k)]
    return 'Contract audit: '+ticker+'\n'+('Missing metadata: '+', '.join(missing) if missing else 'Required basic metadata present.')+'\nNo independently verified settlement feed or contract-specific backtest. This audit is blocked from placing orders. Check /auto separately.'
