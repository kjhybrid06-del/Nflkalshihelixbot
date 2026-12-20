"""Spot proxy and executable quote checks. Never submits orders."""
from decimal import Decimal
from statistics import NormalDist
import math
import time

import requests
import history
import decision
from diagnostics619 import Rejection, stage
from prediction import lower

SYMBOLS = {'KXBTC15M':'BTC', 'KXETH15M':'ETH'}


def ema(values, period):
    result = [values[0]]
    for value in values[1:]:
        result.append(result[-1] + 2*(value-result[-1])/(period+1))
    return result


def indicators(bars, ts):
    # Keys are minute END times. Use exactly the same contiguous history in replay.
    end = int(ts)//60*60
    window = [bars.get(end-60*i) for i in reversed(range(90))]
    if not all(window):
        raise Rejection('incomplete_90m_window', missing=window.count(None), minute_end=end)
    prices, volumes = zip(*window)
    if (any(not math.isfinite(p) or p<=0 for p in prices)
            or any(not math.isfinite(v) or v<0 for v in volumes)):
        raise Rejection('invalid_spot_bar')
    returns = [math.log(b/a) for a,b in zip(prices,prices[1:])]
    mean = sum(returns[-30:])/30
    sigma = math.sqrt(sum((x-mean)**2 for x in returns[-30:])/29)
    changes = [b-a for a,b in zip(prices,prices[1:])]
    up = sum(max(d,0) for d in changes[:14])/14
    down = sum(max(-d,0) for d in changes[:14])/14
    for d in changes[14:]:
        up = (up*13+max(d,0))/14
        down = (down*13+max(-d,0))/14
    macd = [a-b for a,b in zip(ema(prices,12),ema(prices,26))]
    return dict(end=end,price=prices[-1],volume=volumes[-1],volume30=sum(volumes[-30:]),
                sigma=sigma,rsi=100*up/(up+down) if up+down else 50,
                macd=macd[-1],signal=ema(macd,9)[-1],sma5=sum(prices[-5:])/5,
                sma20=sum(prices[-20:])/20,
                momentum=[prices[-1]/prices[-1-i]-1 for i in (1,5,15)])


def spot(series):
    url = 'https://api.exchange.coinbase.com/products/'+SYMBOLS[series]+'-USD/'
    def get(path):
        reply = requests.get(url+path,timeout=5)
        reply.raise_for_status()
        return reply.json()
    with stage('coinbase_bars'):
        end = int(time.time())
        bars = {int(r[0])+60:(float(r[4]),float(r[5]))
                for r in get(f'candles?granularity=60&start={end-6200}&end={end}')}
    with stage('coinbase_ticker'):
        tick = get('ticker')
        now = time.time()
        last = float(tick['price'])
        tick_time = history.timestamp(tick['time'])
        if not 0<=now-tick_time<=30:
            raise Rejection('Stale_or_future_tick',age_s=now-tick_time)
        if not math.isfinite(last) or last<=0:
            raise Rejection('invalid_spot_price')
    with stage('indicators'):
        values = indicators(bars,now)
    values.update(last=last,asof=now,tick_time=tick_time)
    return values


def book(api,ticker,side):
    raw = api.call('GET','markets/'+ticker+'/orderbook',params={'depth':20})['orderbook_fp']
    def levels(name):
        rows = [(Decimal(str(p))*100,Decimal(str(q))) for p,q in raw[name+'_dollars']]
        if not rows or any(not 0<p<100 or q<=0 or not q.is_finite() for p,q in rows):
            raise Rejection('invalid_levels' if rows else 'empty_book', levels=len(rows))
        return sorted(rows,reverse=True)
    bids = levels(side)
    opposite = levels('no' if side=='yes' else 'yes')
    bid,ask = bids[0][0],100-opposite[0][0]
    if bid>=ask:
        raise Rejection('crossed_or_locked',bid_c=float(bid),ask_c=float(ask))
    return dict(bid=float(bid),ask=float(ask),spread=float(ask-bid),
                depth=float(opposite[0][1]),bid_depth=float(bids[0][1]),
                offered=float(sum(q for p,q in opposite if 100-p<=ask+2)))


def fee(qty,price):
    """Standard quadratic taker fee rounded up per order, in cents."""
    return (7*qty*price*(100-price)+9999)//10000


def estimate(values,target,seconds,side,wins,n,price,spread,qty):
    # A fixed heuristic overlay. Only the empirical group gets a Wilson bound.
    if not (target>0 and math.isfinite(target) and seconds>0 and
            0<spread<100 and qty>0 and 0<=wins<=n and side in ('yes','no')
            and 1<=price<=99 and math.isfinite(seconds)):
        raise Rejection('invalid_model_inputs')
    p = values.get('last',values['price'])
    inputs = [p,values['sigma'],*values['momentum'],values['macd'],values['signal'],
              values['sma5'],values['sma20'],values['volume'],values['volume30'],values['rsi']]
    if p<=0 or any(not math.isfinite(x) for x in inputs):
        raise Rejection('nonfinite_or_invalid_indicator')
    sigma = max(values['sigma'],.0001)
    minutes = seconds/60
    m1,m5,m15 = values['momentum']
    trend = (m1+m5/5+m15/15)/3
    acceleration = (values['macd']-values['signal'])/p
    ma = (values['sma5']-values['sma20'])/p
    relative = min(2,30*values['volume']/max(1e-12,values['volume30']))
    drift = (.4*trend+.2*acceleration+.1*ma+.1*sigma*(values['rsi']-50)/50)*relative
    drift = max(-sigma/2,min(sigma/2,drift))
    z = (math.log(p/target)+minutes*drift)/(sigma*math.sqrt(minutes))
    spot_yes = NormalDist().cdf(z)
    conditional = spot_yes if side=='yes' else 1-spot_yes
    prob = .85*((wins+1)/(n+2))+.15*conditional
    bound = lower(wins,n)
    if -1e-12 < bound < 0:bound=0.0  # Wilson roundoff for a zero-win cold start
    charges = fee(qty,price)
    slip = qty*max(1,spread/2)
    net = qty*(prob*100-price)-charges-slip
    conservative = qty*(min(prob,bound)*100-price)-charges-slip
    allowed = bool(decision.gate(wins,n,price,fee=2) and prob>=.85 and conservative>0)
    if not (0<=prob<=1 and 0<=bound<=1 and all(math.isfinite(v) for v in (net,conservative,z))):
        raise Rejection('invalid_probability_output')
    reason = ('sample_below_100' if n<100 else 'wilson_below_85' if bound<.85 else
              'price_plus_2c_gate' if bound*100<=price+2 else
              'probability_below_85' if prob<.85 else
              'nonpositive_net' if conservative<=0 else 'qualified')
    return dict(reason=reason,probability=prob,bound=bound,fees=charges,slippage=slip,net=net,
                conservative=conservative,allowed=allowed)


def evaluate(api,m,series,side,price,wins,n,qty):
    with stage('contract'):
        if series not in SYMBOLS or m.get('strike_type')!='greater_or_equal':
            raise Rejection('unsupported_contract')
        if m.get('floor_strike') is None:
            raise Rejection('missing_target')
        target = float(m['floor_strike'])
        if not math.isfinite(target) or target<=0:
            raise Rejection('invalid_target')
        close = history.timestamp(m['close_time'])
    with stage('spot'):
        values = spot(series)
    with stage('orderbook'):
        depth = book(api,m['ticker'],side)
    now = time.time()
    seconds = close-now
    with stage('freshness'):
        if not 120<=seconds<=300:
            raise Rejection('outside_entry_window',seconds_left=seconds)
        if not 0<=now-values['asof']<=10:
            raise Rejection('stale_analysis',age_s=now-values['asof'])
        if not 0<=now-values.get('tick_time',values['asof'])<=30:
            raise Rejection('tick_expired_during_book_read',age_s=now-values['tick_time'])
        if values['end']!=int(now)//60*60:
            raise Rejection('minute_rolled_during_analysis')
        if depth['ask']!=price:
            raise Rejection('book_ask_changed',quote_c=price,ask_c=depth['ask'])
        if depth['depth']<qty:
            raise Rejection('insufficient_depth',depth=depth['depth'],required=qty)
    with stage('probability'):
        signal = estimate(values,target,seconds,side,wins,n,price,depth['spread'],qty)
    return dict(signal,depth=depth,target=target,observed=now,spot=values['last'])


def describe(api,series):
    markets = api.call('GET','markets',params={'series_ticker':series,'status':'open','limit':100})['markets']
    m = min((x for x in markets if x['status']=='active' and x['strike_type']=='greater_or_equal'
             and x.get('floor_strike') and history.timestamp(x['close_time'])>time.time()),
            key=lambda x:history.timestamp(x['close_time']))
    v = spot(series)
    d = book(api,m['ticker'],'yes')
    target = float(m['floor_strike'])
    remaining = int(history.timestamp(m['close_time'])-time.time())
    settlement = m.get('expected_expiration_time','unknown')
    moves = ' / '.join(f'{x:+.3%}' for x in v['momentum'])
    return (f"{m['ticker']} | close in {remaining}s | expected expiry {settlement}\n"
            f"Coinbase proxy ${v['last']:,.2f} vs target ${target:,.2f} ({v['last']-target:+.2f})\n"
            f"1/5/15m {moves} | 1m vol {v['sigma']:.3%}\n"
            f"Volume 1/30m {v['volume']:.3f}/{v['volume30']:.3f} {SYMBOLS[series]} | Kalshi {m.get('volume_fp','?')} contracts\n"
            f"RSI14 {v['rsi']:.1f} | MACD/signal {v['macd']:.3f}/{v['signal']:.3f} | SMA5/20 {v['sma5']:.2f}/{v['sma20']:.2f}\n"
            f"YES bid/ask {d['bid']:g}/{d['ask']:g}¢ | spread {d['spread']:g}¢ | "
            f"size {d['bid_depth']:g}/{d['depth']:g} | offered within 2¢ {d['offered']:g}")
