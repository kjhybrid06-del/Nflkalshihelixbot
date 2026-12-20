"""Chronological holdout evaluation of daily financial threshold forecasts.
Research only: daily closes are not interchangeable with Kalshi settlement feeds.
"""
import math, gzip, json, datetime as dt
import intelligence

def lower(w,n):
    if not n:return 0.0
    p=w/n; z=1.96
    return (p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)

def evaluate(prices, threshold):
    if not math.isfinite(threshold) or threshold<=0:raise ValueError('Threshold must be positive')
    if len(prices)<300:raise ValueError('Need at least 300 daily closes')
    if any(not math.isfinite(x) or x<=0 for x in prices):raise ValueError('Invalid close')
    # Estimate probability using trailing 60 returns; holdout never enters its own forecast.
    def forecast(i,ratio):
        returns=[prices[j]/prices[j-1] for j in range(i-59,i+1)]
        return (1+sum(x>=ratio for x in returns))/62
    ratio=threshold/prices[-1]
    p=forecast(len(prices)-1,ratio)
    side='yes' if p>=.5 else 'no'; confidence=max(p,1-p)
    outcomes=[]; scores=[]
    for i in range(max(60,len(prices)//2),len(prices)-1):
        q=forecast(i,ratio); y=int(prices[i+1]/prices[i]>=ratio)
        scores.append((q-y)**2)
        if (side=='yes' and q>=.85) or (side=='no' and q<=.15):outcomes.append(y if side=='yes' else 1-y)
    n=len(outcomes); w=sum(outcomes); bound=lower(w,n)
    return {'side':side,'probability':confidence,'holdout_n':n,'holdout_wins':w,'lower_bound':bound,'brier':sum(scores)/len(scores),'passes_research_gate':confidence>=.85 and n>=100 and bound>=.85}

def report(symbol,threshold):
    if symbol not in intelligence.SYMBOLS:raise ValueError('Unsupported symbol')
    r=intelligence.archive()
    try:row=r.db.execute("SELECT observed,payload FROM archive WHERE source='prices' AND key=? ORDER BY observed DESC LIMIT 1",(symbol,)).fetchone()
    finally:r.db.close()
    if not row:raise ValueError('No cached prices')
    data=json.loads(gzip.decompress(row[1]))['chart']['result'][0]
    timestamps=data['timestamp']; closes=data['indicators']['quote'][0]['close']
    pairs=[(t,float(p)) for t,p in zip(timestamps,closes) if p is not None]
    # Exclude most recent bar, which may be incomplete.
    pairs=pairs[:-1]
    if any(b[0]<=a[0] for a,b in zip(pairs,pairs[1:])):raise ValueError('Unordered bars')
    result=evaluate([p for _,p in pairs],threshold)
    return (f'{symbol}: next daily close >= {threshold:g}\nLast completed candidate bar: {dt.datetime.fromtimestamp(pairs[-1][0],dt.timezone.utc).date()}\nEstimated {result["side"]}: {result["probability"]:.1%}\nHoldout: {result["holdout_wins"]}/{result["holdout_n"]}; Wilson lower bound {result["lower_bound"]:.1%}\nBrier: {result["brier"]:.3f}\nResearch gate: {result["passes_research_gate"]}\nNot a validated Kalshi settlement model; no order placed.')
