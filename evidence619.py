"""Prospective, non-overlapping validation. No order methods."""
import json
import sqlite3
import online619
from collections import defaultdict
from prediction import lower

WEEK=7*86400
PERIOD=2*WEEK
EMPTY=(0,0,0,0,0.,0.,0.,False)


def assess(rows):
    # One event per group. Each week's profit is measured net of entry fee and slip.
    n=len(rows)
    if n<100 or lower(sum(r[1] for r in rows),n)<.85:
        return False
    for week in (0,1):
        part=[r for r in rows if r[0]==week]
        if len(part)<25 or sum(r[2] for r in part)<=0:
            return False
    return sum(r[3] for r in rows)<sum(r[4] for r in rows)


class Ledger:
    def __init__(self,path,now):
        self.db=sqlite3.connect(path,timeout=10,isolation_level=None)
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS epoch(start INTEGER);
        CREATE TABLE IF NOT EXISTS observations(
            cohort TEXT,event TEXT,ticker TEXT,side TEXT,seen REAL,due REAL,
            trial INTEGER,prob REAL,mid REAL,cost REAL,qty INTEGER,
            win INTEGER,resolved REAL,details TEXT,
            PRIMARY KEY(cohort,event));
        CREATE INDEX IF NOT EXISTS settlement_queue ON observations(resolved,due);
        CREATE INDEX IF NOT EXISTS by_ticker ON observations(ticker);
        CREATE TABLE IF NOT EXISTS reviews85(
            end INTEGER,cohort TEXT,n INTEGER,wins INTEGER,week1 REAL,week2 REAL,
            enabled INTEGER,PRIMARY KEY(end,cohort));
        CREATE TABLE IF NOT EXISTS latest(ticker TEXT, side TEXT, seen REAL, data TEXT,
            PRIMARY KEY(ticker,side));
        """)
        self.db.execute('INSERT INTO epoch SELECT ? WHERE NOT EXISTS(SELECT 1 FROM epoch)',(int(now),))
        online619.setup(self.db,now)
        self.start=self.db.execute('SELECT start FROM epoch').fetchone()[0]

    def record(self,rows,now):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for x in rows:
                data=json.dumps(x,allow_nan=False,separators=(',',':'))
                self.db.execute('INSERT OR REPLACE INTO latest VALUES(?,?,?,?)',
                                (x['ticker'],x['side'],x['observed'],data))
                online619.remember(self.db,x)
                if not x['learn']:continue
                cost=x['price']*x['qty']+x['fees']+x['slippage']
                self.db.execute("""INSERT OR IGNORE INTO observations VALUES(
                    ?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,?)""",(
                    x['group'],x['event'],x['ticker'],x['side'],x['observed'],x['due'],
                    x['trial'],x['probability'],x['midpoint'],cost,x['qty'],data))
            self.db.execute('DELETE FROM latest WHERE seen<?',(now-86400,))
            self.db.execute('COMMIT')
        except Exception:
            if self.db.in_transaction:self.db.rollback()
            raise

    def due(self,now):
        return [r[0] for r in self.db.execute("""SELECT ticker FROM (
           SELECT ticker,due FROM observations WHERE resolved IS NULL AND due<=?
           UNION ALL SELECT ticker,due FROM paper WHERE resolved IS NULL AND due<=?)
           GROUP BY ticker ORDER BY min(due) LIMIT 30""",(now,now))]

    def settle(self,ticker,m,now):
        # One commit for the retry time, learner and observation outcome.
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self._apply_settlement(ticker,m,now)

    def _apply_settlement(self,ticker,m,now):
        import history
        self.db.execute('UPDATE observations SET due=? WHERE ticker=? AND resolved IS NULL',(now+600,ticker))
        self.db.execute('UPDATE paper SET due=? WHERE ticker=? AND resolved IS NULL',(now+600,ticker))
        if m.get('ticker')!=ticker or m.get('status')!='finalized' or not m.get('settlement_ts'):
            return
        t=history.timestamp(m['settlement_ts'])
        if t>=now:return
        result=m.get('result')
        if result not in ('yes','no') or float(m.get('settlement_value_dollars',result=='yes'))!=int(result=='yes'):
            online619.resolve(self.db,ticker,None,t,now)
            self.db.execute('UPDATE observations SET resolved=? WHERE ticker=? AND resolved IS NULL',(now,ticker))
            return
        online619.resolve(self.db,ticker,result,t,now)
        self.db.execute("""UPDATE observations SET win=(side=?),resolved=?
            WHERE ticker=? AND seen<? AND resolved IS NULL""",(result,now,ticker,t))

    def review(self,now):
        end=self.start+int((now-self.start)//PERIOD)*PERIOD
        if end<=self.start:return set()
        if not self.db.execute('SELECT 1 FROM reviews85 WHERE end=? AND cohort=?',(end,'__done__')).fetchone():
            groups=defaultdict(list)
            confirmed=defaultdict(lambda:[0,0])
            for group,seen,win,cost,qty,p,mid,resolved in self.db.execute("""SELECT cohort,seen,
                    win,cost,qty,prob,mid,resolved FROM observations WHERE trial=85 AND seen>=? AND seen<?""",
                    (end-PERIOD,end)):
                # Count unknowns as losses so slow or void settlements cannot boost results.
                if resolved and resolved<end and win is not None:
                    confirmed[group][int(seen>=end-WEEK)]+=1
                y=win if resolved and resolved<end and win is not None else 0
                groups[group].append((int(seen>=end-WEEK),y,100*qty*y-cost,(p-y)**2,(mid-y)**2))
            self.db.execute('BEGIN IMMEDIATE')
            try:
                for group,rows in groups.items():
                    weekly=[sum(r[2] for r in rows if r[0]==i) for i in (0,1)]
                    enough=sum(confirmed[group])>=100 and min(confirmed[group])>=25
                    self.db.execute('INSERT INTO reviews85 VALUES(?,?,?,?,?,?,?)',
                        (end,group,len(rows),sum(r[1] for r in rows),*weekly,int(enough and assess(rows))))
                self.db.execute("INSERT INTO reviews85 VALUES(?,'__done__',0,0,0,0,0)",(end,))
                self.db.execute('COMMIT')
            except Exception:
                if self.db.in_transaction:self.db.rollback()
                raise
        return {g for g, in self.db.execute('SELECT cohort FROM reviews85 WHERE end=? AND enabled=1',(end,))}

    def stats(self,now):
        enabled=self.review(now)
        data={}
        for row in self.db.execute("""SELECT cohort,count(win),coalesce(sum(win),0),
              sum(trial=85),sum(CASE WHEN trial=85 THEN win ELSE 0 END),
              sum(CASE WHEN trial=85 THEN win*100*qty-cost ELSE 0 END),
              sum(CASE WHEN trial=85 THEN (prob-win)*(prob-win) ELSE 0 END),
              sum(CASE WHEN trial=85 THEN (mid-win)*(mid-win) ELSE 0 END)
              FROM observations WHERE resolved<? AND win IS NOT NULL GROUP BY cohort""",(now,)):
            data[row[0]]=(*row[1:],row[0] in enabled)
        return data
