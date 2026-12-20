"""Read-only public smoke test, isolated state. No account object."""
import tempfile,time,json,sqlite3,history,universe619,evidence619
from pathlib import Path
def run():
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'worker.sqlite3'
        conn=sqlite3.connect(path)
        conn.execute('CREATE TABLE samples(event TEXT,side TEXT,ticker TEXT,series TEXT,bucket INTEGER,due REAL,win INTEGER,PRIMARY KEY(event,side))')
        history.seed(conn,history.SNAPSHOT);conn.commit();conn.close()
        u=universe619.Universe(path,'https://external-api.kalshi.com/trade-api/v2',20)
        u.production=True
        import research,intelligence
        store=research.Research(str(Path(d)/'intelligence.sqlite3'))
        store.save('sports','nfl',intelligence.fetch_scoreboard('football/nfl'))
        store.db.close()
        db=evidence619.Ledger(Path(d)/'models.db',time.time())
        for i in range(2):
            start=time.time()
            rows=u.cycle(db)
            print(round(time.time()-start,2),u.report,u.paper_report,dict(u.errors),flush=True)
        db.db.close()
if __name__=='__main__':run()
