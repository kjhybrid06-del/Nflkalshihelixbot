import game619
"""Read-only contract interpretation, point-in-time research and cost models."""
from decimal import Decimal as D, ROUND_CEILING
import csv
import gzip
import hashlib
import json
import math
import re
import sqlite3
from statistics import NormalDist
from pathlib import Path

import history
import online619
import enrichment619
import intelligence
import nextgen
import prediction
import signals619

LANES = {
    'crypto': ('KXBTC15M','KXETH15M','KXSOL15M','KXXRP15M','KXBTC','KXETH'),
    'NFL props': ('KXNFLPASSYDS','KXNFLRSHYDS','KXNFLRECYDS','KXNFLREC'),
    'NBA props': ('KXNBAPTS','KXNBAAST','KXNBAREB'),
    'college': ('KXNCAAFGAME','KXNCAAMBGAME','KXNCAAWBGAME'),
    'sports': ('KXNHLGAME','KXMLBGAME','KXNBAGAME','KXWNBAGAME'),
    'stock prices': (),
    'indexes': ('KXINXU','KXNASDAQ100U','KXINX','KXNASDAQ100'),
    'commodities': ('KXGOLDD','KXWTI','KXGOLDH','KXSILVERD'),
    'weather': ('KXHIGHNY','KXHIGHDEN','KXHIGHCHI','KXHIGHMIA','KXRAINNY'),
    'politics': ('KXTRUMPMEETING','KXTRUMPAPPROVAL'),
    'elections': ('KXHOUSE','KXSENATE','KXPRES'),
    'other': ('KXFED','KXCPI')
}
SYMBOLS = {'KXGOLDD':'GC=F','KXGOLDH':'GC=F','KXWTI':'CL=F','KXSILVERD':'SI=F',
           'KXINXU':'^GSPC','KXNASDAQ100U':'^NDX','KXSOL15M':'SOL-USD'}
LEAGUES = {'KXNCAAFGAME':'ncaaf','KXNCAAMBGAME':'ncaab','KXNCAAWBGAME':'ncaaw',
           'KXNHLGAME':'nhl','KXMLBGAME':'mlb','KXWNBAGAME':'wnba'}
PROPS = {'KXNFLPASSYDS':('passing','pass_yards','passing yards'),
         'KXNFLRSHYDS':('rushing','rush_yards','rushing yards'),
         'KXNFLRECYDS':('receiving','yards','receiving yards'),
         'KXNFLREC':('receiving','receptions','receptions'),
         'KXNBAPTS':('nba','points','points'),'KXNBAAST':('nba','assists','assists'),
         'KXNBAREB':('nba','rebounds','rebounds')}
# Seconds before scheduled start for sports, before close for financial contracts.
WINDOW = {'crypto':(120,300),'NFL props':(900,7200),'NBA props':(900,5400),
          'college':(900,7200),'sports':(900,7200),'stock prices':(900,3600),
          'indexes':(600,3600),'commodities':(900,5400),'other':(3600,21600),'weather':(3600,21600),'politics':(21600,86400),'elections':(21600,86400)}
STOCK = re.compile(r'\b(stock|share) (price|close|closes|above|below)|\bshares? (?:of .+ )?close (?:above|below)',re.I)
TICKER = re.compile('[A-Z0-9-]{2,120}')


def lane(meta):
    s=meta['ticker']
    for name,items in LANES.items():
        if s in items:
            return name
    if s.startswith('KXNCAA'):
        return 'college'
    if meta.get('category')=='Sports':
        if re.search('player|passing yards|receptions|touchdowns|rebounds|assists',meta.get('title',''),re.I):
            if s.startswith('KXNFL'):return 'NFL props'
            if s.startswith('KXNBA'):return 'NBA props'
        return 'sports'
    if stock(meta):
        return 'stock prices'
    if re.search(r'S&P 500|Nasdaq.100|Dow Jones|Russell 2000',meta.get('title',''),re.I):
        return 'indexes'
    return {'Crypto':'crypto','Commodities':'commodities','Climate and Weather':'weather','Elections':'elections','Politics':'politics'}.get(meta.get('category'),'other')


def fee(meta,qty,price):
    if meta.get('fee_type') not in ('quadratic','quadratic_with_maker_fees'):
        return None
    if meta.get('fee_multiplier') in (None,'') or isinstance(meta.get('fee_multiplier'),bool):return None
    mult=D(str(meta['fee_multiplier']))
    if not mult.is_finite() or meta.get('fee_multiplier') is None or not 0<=mult<=1:
        return None
    return int((D(7)*qty*price*(100-price)*mult/10000).to_integral_value(rounding=ROUND_CEILING))


def cached(root,source,key,now):
    path=root/'intelligence.sqlite3'
    if not path.is_file():return None
    db=sqlite3.connect(f'{path.as_uri()}?mode=ro',uri=True,timeout=1)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive'").fetchone():return None
        row=db.execute('SELECT observed,payload FROM archive WHERE source=? AND key=? AND observed<=? ORDER BY observed DESC LIMIT 1',
                       (source,key,now)).fetchone()
        return json.loads(gzip.decompress(row[1])) if row and now-row[0]<=28800 else None
    finally:
        db.close()


from functools import lru_cache

@lru_cache(maxsize=8)
def player_index(path,version,field):
    players={}
    with gzip.open(path,'rt',encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row.get(field) and int(row['week'])>0:
                players.setdefault(row['player_display_name'].casefold(),[]).append(
                    (int(row['season']),int(row['week']),float(row[field])))
    return players

def context(meta,root,now):
    """Load each source once per series, outside the per-market scoring loop."""
    s=meta['ticker']
    kind=lane(meta)
    data={}
    if s in enrichment619.CITIES:
        data['highs']=enrichment619.weather(s,int(now)//3600)
    if kind in ('NBA props','NFL props','college','sports'):
        league=LEAGUES.get(s,'nba' if s.startswith('KXNBA') else 'nfl' if s.startswith('KXNFL') else '')
        if league:
            data['events']=game619.schedule(intelligence.SPORTS[league],now) if league in intelligence.SPORTS else []
        if s in PROPS and kind=='NFL props':
            data['logs']=game619.load(root)
            filename,field,_=PROPS[s]
            path=nextgen.ROOT/(filename+'.csv.gz')
            if path.is_file() and 0<=now-path.stat().st_mtime<=172800:
                data['players']=player_index(path,path.stat().st_mtime_ns,field)
    symbol=SYMBOLS.get(s)
    if kind=='stock prices':
        matches=[x for x in intelligence.SYMBOLS if x.isalpha() and re.search(r'\b'+x+r'\b',str(meta.get('title') or ''))]
        if len(matches)==1:symbol=matches[0]
        if not matches:
            for company,code in [('Apple','AAPL'),('Microsoft','MSFT'),('Nvidia','NVDA'),('Amazon','AMZN'),('Alphabet','GOOGL'),('Tesla','TSLA')]:
                if re.search(r'\b'+company+r'\b',str(meta.get('title') or ''),re.I):matches.append(code)
            if len(matches)==1:symbol=matches[0]
    if symbol:
        data['indicator']=cached(root,'indicators',symbol,now)
        data['symbol']=symbol
    return data


def start_time(m,ctx):
    return game619.kickoff(m,ctx)

def event_fee(meta,event):
    data=dict(meta)
    kind=event.get('fee_type_override')
    mult=event.get('fee_multiplier_override')
    if kind is not None or mult is not None:
        data.update(fee_type=kind,fee_multiplier=mult)
    return data

def stock(meta):
    text=' '.join(str(meta.get(k) or '') for k in ('title','sub_title','subtitle','ticker'))
    if meta.get('category') in ('Politics','Elections','Sports'):return False
    if re.search(r'earnings|revenue|KPI|stock ban|vote share|stock split',text,re.I):return False
    return bool(STOCK.search(text) or (re.search(r'\b(AAPL|MSFT|NVDA|AMZN|GOOGL?|META|TSLA|Apple|Microsoft|Nvidia|Amazon|Tesla|Alphabet)\b',text,re.I)
        and re.search(r'close[sd]?|above|below|price|\$',text,re.I)))

def rules(meta,m,ctx):
    s=meta['ticker']
    kind=lane(meta)
    text=m.get('rules_primary') or ''
    secondary=m.get('rules_secondary') or ''
    sources=[r['name'] for r in meta.get('settlement_sources') or [] if r.get('name')]
    close=history.timestamp(m['close_time'])
    ref=close
    proof=False
    strike=m.get('strike_type')
    target=m.get('floor_strike')
    if kind in ('sports','college','NFL props','NBA props'):
        ref=start_time(m,ctx)
        if s in PROPS:
            proof=(strike=='greater' and target is not None and PROPS[s][2] in text.lower()
                   and 'records ' in text and 'game originally scheduled' in text and bool(secondary))
        elif s in LEAGUES or s in ('KXNFLGAME','KXNBAGAME'):
            proof=(strike=='structured' and ' wins ' in text and 'game originally scheduled' in text and bool(secondary))
    elif s in ('KXBTC15M','KXETH15M','KXSOL15M'):
        code={'KXBTC15M':'BRTI','KXETH15M':'ETHUSDRTI','KXSOL15M':'SOLUSDRTI'}[s]
        proof=(strike=='greater_or_equal' and target is not None and 'CF Benchmarks' in sources
               and ('sixty seconds of CF Benchmarks\' '+code+' before') in text
               and 'is at least' in text and close-history.timestamp(m['open_time'])==900)
    elif s in ('KXINXU','KXNASDAQ100U','KXGOLDD','KXWTI','KXHIGHNY'):
        token={'KXINXU':'S&P 500 index value','KXNASDAQ100U':'Nasdaq 100 index value',
               'KXGOLDD':'1-minute candlestick for gold','KXWTI':'daily settlement price for WTI',
               'KXHIGHNY':'maximum temperature recorded at New York City'}[s]
        proof=(token in text and target is not None and strike in ('greater','greater_or_equal')
               and ('above' in text or 'greater than' in text) and bool(secondary))
    if s in game619.FIELDS:
        player=m.get('yes_sub_title','').partition(':')[0].strip()
        proof=bool(proof and player and float(target)%1==.5 and
            f'{player} records {int(float(target)+.5)}+ {PROPS[s][2]}'.lower() in text.lower()
            and 'live play' in secondary.lower() and 'fair market price' in secondary.lower()
            and any(re.match(r'https://(www[.])?nfl[.]com/',x.get('url') or '') for x in meta.get('settlement_sources',[])))
    if not text or not sources or m.get('market_type')!='binary' or float(m.get('notional_value_dollars') or 0)!=1:
        proof=False
    # Preserve exact rule text per contract for later review and pre-submit comparison.
    digest=hashlib.sha256(json.dumps([text,secondary,sources,strike,target,close,meta.get('contract_terms_url')],
                                     sort_keys=True).encode()).hexdigest()
    return ref,proof,digest


def proxy(meta,m,ctx,now):
    s=meta['ticker']
    target=m.get('floor_strike')
    if ctx.get('highs'):
        return enrichment619.temperature(m,ctx['highs'])
    if target is None:return None
    if s in PROPS:
        name=m.get('yes_sub_title','').split(':')[0].strip().casefold()
        if PROPS[s][0]=='nba':
            return enrichment619.basketball(name,PROPS[s][1],ctx.get('events',[]),target)
        rows=sorted(ctx.get('players',{}).get(name,[]))[-20:]
        if len(rows)>=8:
            return (1+sum(x[2]>target for x in rows))/(len(rows)+2)
    bar=ctx.get('indicator')
    if bar and target>0 and bar['close']>0 and m.get('strike_type') in ('greater','greater_or_equal'):
        days=max((history.timestamp(m['close_time'])-now)/86400,1/24)
        z=(math.log(bar['close']/target)+days*bar['momentum20']/20)/(max(bar['daily_volatility20'],.001)*math.sqrt(days))
        return NormalDist().cdf(z)
    return None

def score(meta,m,ctx,side,now,reserve,stats):
    """Estimate at the current ask. A forecast alone has no execution authority."""
    ticker=m['ticker']
    s=meta['ticker']
    kind=lane(meta)
    event=m['event_ticker']
    if (not TICKER.fullmatch(ticker) or not event.startswith(s+'-')
            or not ticker.startswith(event+'-') or m['status']!='active' or m.get('result')
            or history.timestamp(m['close_time'])<=now):
        return None
    ref,proof,digest=rules(meta,m,ctx)
    low,high=WINDOW[kind]
    inside=bool(ref and low<=ref-now<=high)
    raw=m.get(side+'_ask_dollars')
    bid=m.get(side+'_bid_dollars')
    if raw is None or bid is None:return None
    ask=D(str(raw))*100
    bid=D(str(bid))*100
    if not 0<bid<ask<100:return None
    midpoint=float(ask+bid)/200
    price=float(ask)
    qty=int(200//(price+reserve))
    spread=float(ask-bid)
    bucket=int(price//5)
    player=None
    if s in game619.FIELDS:
        player=game619.sample(s,m,ctx,now,ref)
        if not player:return None
    feature=player['estimate'] if player else proxy(meta,m,ctx,now)
    variant='archive' if feature is not None else 'book'
    if player:variant='logs-v2-'+player['position']+'-'+str(player['minimum'])
    if s in signals619.SYMBOLS:
        variant='spot' if 'spot' in ctx else 'book'
        proof=proof and variant=='spot'
    if feature is not None and side=='no':feature=1-feature
    if variant=='spot' and (now-ctx['spot']['asof']>10 or now-ctx['spot']['tick_time']>30):
        proof=False
    source=','.join(sorted(x['name'] for x in meta.get('settlement_sources') or []))
    group=json.dumps(['v1',s,m.get('strike_type'),variant,side,bucket,source,meta.get('fee_type'),
                      meta.get('fee_multiplier'),low,high,meta.get('contract_terms_url'),reserve],separators=(',',':'))
    n,w,test_n,test_w,pnl,error,base_error,promoted=stats(group)
    empirical=(w+10*midpoint)/(n+10)
    probability=.85*empirical+.15*(midpoint if feature is None else feature)
    if variant=='spot' and 0<ref-now<=300 and qty and price>=1:
        model=signals619.estimate(ctx['spot'],float(m['floor_strike']),ref-now,side,w,n,price,spread,qty)
        probability=model['probability']
    learner=online619.key(s,side,bucket,variant,inside and proof)
    state=getattr(stats,'experts',{}).get(learner)
    probability,experts=online619.forecast(state,probability,midpoint)
    if player:
        probability=feature
        experts[0]=feature
    if not 0<=probability<=1 or not math.isfinite(probability):return None
    whole=ask==int(ask)
    cost=fee(meta,qty,int(ask)) if whole and qty else None
    slip=qty*max(1,spread/2)
    net=None if cost is None else qty*(100*probability-price)-cost-slip
    bound=prediction.lower(w,n)
    conservative=None if cost is None else qty*(100*min(bound,probability)-price)-cost-slip
    size=float(m.get(side+'_ask_size_fp') or (m.get('yes_bid_size_fp') if side=='no' else 0) or 0)
    checks=[(proof,'rules_unverified'),(inside,'schedule_unknown' if not ref else 'outside_window'),
            (whole,'fractional_quote'),(cost is not None and bool(qty),'fee_or_size_unknown'),
            (math.isfinite(size) and size>=qty,'thin_book'),(n>=100,'training_below_100'),
            (100*bound>price+2,'price_gate'),(conservative is not None and conservative>0,'net_not_positive')]
    blocked=next((reason for passed,reason in checks if not passed),None)
    threshold=.85
    confidence=min(probability,bound)
    trial=0 if blocked or confidence<threshold else 85
    if player and not blocked:blocked='official_active_unverified'
    if not blocked:
        if confidence<threshold:blocked='below_threshold'
        elif trial==85:
            if test_n<100:blocked='holdout_below_100'
            elif prediction.lower(test_w,test_n)<.85:blocked='holdout_wilson'
            elif pnl<=0 or error>=base_error:blocked='holdout_performance'
    return dict(player_stats=player,forward_pass=bool(promoted),learner=learner,experts=experts,ticker=ticker,event=event,series=s,category=kind,side=side,group=group,
                digest=digest,model=variant,rule=m.get('rules_primary',''),secondary=m.get('rules_secondary',''),
                target=m.get('floor_strike'),observed=now,ref=ref,price=price,qty=qty,midpoint=midpoint,
                probability=probability,bound=bound,fees=cost,slippage=slip,net=net,
                conservative=conservative,n=n,wins=w,test_n=test_n,threshold=threshold,reason=blocked or 'qualified',
                eligible=not blocked,trial=trial,learn=bool(inside and proof and whole and cost is not None),
                due=max(now+60,min(history.timestamp(m['close_time']),history.timestamp(m.get('expected_expiration_time') or m['close_time']))+300))
