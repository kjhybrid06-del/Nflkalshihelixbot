"""Conservative candidate gate; no fabricated model probabilities."""
import math, time, gzip, json
from research import brier
import intelligence

def gate(wins, total, price, fee=20):
    if total < 100 or not 0 <= wins <= total or not 1 <= price <= 99:
        return None
    p=wins/total; z=1.96
    lower=(p+z*z/(2*total)-z*math.sqrt(p*(1-p)/total+z*z/(4*total*total)))/(1+z*z/total)
    return lower if lower>=.85 and lower*100>price+fee else None

def status():
    r=intelligence.archive()
    try:
        rows=r.db.execute("SELECT a.key,a.observed,a.payload FROM archive a JOIN (SELECT key,max(observed) t FROM archive WHERE source='status' GROUP BY key) b ON a.key=b.key AND a.observed=b.t WHERE a.source='status'").fetchall()
        ok=[]; failed=[]
        for key,ts,payload in rows:
            d=json.loads(gzip.decompress(payload)); (ok if d.get('ok') else failed).append(key if d.get('ok') else f"{key} ({d.get('http_status') or d.get('error','unknown')})")
        return '85% minimum probability gate configured.\nSuccessful collectors: '+(', '.join(ok) or 'none')+'\nFailed collectors: '+(', '.join(failed) or 'none')+'\nAutonomous entries blocked: no independently validated market-specific model.'
    finally:r.db.close()
