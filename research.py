"""Read-only research archive. No order submission or automated betting."""
import sqlite3, gzip, json, time, os
from pathlib import Path
import requests

class Research:
    def __init__(self, path):
        self.db=sqlite3.connect(path,timeout=30)
        self.db.execute("PRAGMA busy_timeout=30000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute('CREATE TABLE IF NOT EXISTS archive(source TEXT, key TEXT, observed INTEGER, payload BLOB, PRIMARY KEY(source,key,observed))')
        self.db.execute('CREATE TABLE IF NOT EXISTS cursors(source TEXT PRIMARY KEY,cursor TEXT)')
    def save(self,source,key,data):
        self.db.execute('INSERT OR REPLACE INTO archive VALUES(?,?,?,?)',(source,key,int(time.time()),gzip.compress(json.dumps(data).encode())))
        self.db.commit()
    def collect(self,api,endpoint,field,pages=3,params=None):
        row=self.db.execute('SELECT cursor FROM cursors WHERE source=?',(endpoint,)).fetchone()
        cursor=row[0] if row else None
        count=0
        for _ in range(pages):
            q={'limit':100,**(params or {})}
            if cursor:q['cursor']=cursor
            data=api.call('GET',endpoint,params=q)
            rows=data[field]
            for item in rows:
                key=item.get('ticker') or item.get('trade_id') or item.get('event_ticker')
                if key:self.save(endpoint,key,item);count+=1
            cursor=data.get('cursor') or None
            self.db.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(endpoint,cursor));self.db.commit()
            if not cursor:break
        return count
    def import_json(self,source,path):
        rows=json.loads(Path(path).read_text())
        if not isinstance(rows,list):raise ValueError('Expected JSON array')
        for i,row in enumerate(rows):self.save(source,str(row.get('id',i)),row)
        return len(rows)
    def summary(self):
        return '\n'.join(f'{s}: {n} records' for s,n in self.db.execute('SELECT source,count(*) FROM archive GROUP BY source')) or 'Archive empty.'

def brier(records):
    """Evaluate timestamped predictions against binary outcomes; not a trading signal."""
    if not records:raise ValueError('No observations')
    scores=[]
    for r in records:
        p=float(r['probability']); y=r['outcome']
        if not 0<=p<=1 or y not in (0,1) or r['predicted_at']>=r['resolved_at']:raise ValueError('Invalid observation')
        scores.append((p-y)**2)
    return sum(scores)/len(scores)
