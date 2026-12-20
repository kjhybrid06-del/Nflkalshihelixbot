"""Read-only NFL Next Gen Stats cache; no order execution."""
import csv, gzip, io, os, time, threading
from pathlib import Path
import requests

KINDS=('passing','rushing','receiving')
BASE='https://github.com/nflverse/nflverse-data/releases/download/nextgen_stats/ngs_'
ROOT=Path(os.getenv('HELIX_DB_PATH','/data/helix.sqlite3')).parent/'nextgen'

def refresh(root=ROOT, session=requests):
    root.mkdir(parents=True,exist_ok=True)
    result={}
    for kind in KINDS:
        path=root/(kind+'.csv.gz')
        try:
            r=session.get(BASE+kind+'.csv',timeout=(10,90)); r.raise_for_status()
            raw=r.content
            if len(raw)>50_000_000: raise ValueError('Dataset exceeds size limit')
            reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
            if not {'season','week','player_display_name'}.issubset(reader.fieldnames or []): raise ValueError('Unexpected schema')
            count=sum(1 for row in reader if int(row['season'])>=2016)
            if not count: raise ValueError('Empty dataset')
            tmp=path.with_suffix('.tmp'); tmp.write_bytes(gzip.compress(raw)); os.replace(tmp,path)
            result[kind]=f'{count} rows'
        except Exception as exc: result[kind]=f'FAILED ({type(exc).__name__}); previous cache retained'
    return result

def status(root=ROOT):
    return '\n'.join(f'{k}: '+(f'cache age {(time.time()-p.stat().st_mtime)/3600:.1f} hours' if p.exists() else 'not downloaded') for k in KINDS for p in [root/(k+'.csv.gz')])

def player(name,root=ROOT):
    output=[]
    for kind in KINDS:
        path=root/(kind+'.csv.gz')
        if not path.exists(): continue
        with gzip.open(path,'rt',encoding='utf-8-sig') as f:
            rows=[r for r in csv.DictReader(f) if r['player_display_name'].casefold()==name.casefold() and int(r['week'])>0]
        rows.sort(key=lambda r:(int(r['season']),int(r['week'])),reverse=True)
        for r in rows[:3]:
            fields={'passing':['attempts','avg_time_to_throw','completion_percentage_above_expectation'],'rushing':['rush_attempts','rush_yards','rush_yards_over_expected'],'receiving':['targets','receptions','avg_separation','avg_yac_above_expectation']}[kind]
            output.append(f"{kind} {r['season']} W{r['week']}: "+', '.join(f'{k}={r[k]}' for k in fields if r.get(k) not in (None,'')))
    return '\n'.join(output) or 'No matching weekly data in cache; use full player name.'

def start():
    def loop():
        while True:
            print('NGS refresh:',refresh(),flush=True)
            time.sleep(86400)
    threading.Thread(target=loop,daemon=True,name='nextgen-refresh').start()
