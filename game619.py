"""Public schedules and player game records. No exchange/account writes."""
import csv,datetime as dt,gzip,io,json,math,os,re,threading,time,unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
import history

ET=ZoneInfo('America/New_York')
FIELDS={'KXNFLREC':('receptions',('WR','TE')),'KXNFLRECYDS':('receiving_yards',('WR','TE')),
        'KXNFLPASSYDS':('passing_yards',('QB',)),'KXNFLRSHYDS':('rushing_yards',('RB',))}
def name(x):
    return re.sub('[^a-z0-9]','',unicodedata.normalize('NFKD',x).casefold())

def records(games,seasons):
    dates={r['game_id']:r['gameday'] for r in games if r['home_score'] and r['away_score']}
    rows=[]
    for season in seasons:
        for r in season:
            if r['position'] not in ('QB','RB','TE','WR') or r['game_id'] not in dates:continue
            if not r['player_id'] or not r['player_display_name']:continue
            row={k:r[k] for k in ('player_id','player_display_name','team','position','game_id')}
            row['date']=dates[r['game_id']]
            for field,_ in FIELDS.values():
                if r[field]!='':row[field]=int(float(r[field]))
            rows.append(row)
    if not rows:raise ValueError('No game logs')
    return rows

def refresh(root):
    def download(url):
        r=requests.get(url,timeout=(5,40));r.raise_for_status()
        return list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig'))))
    games=download('https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv')
    year=max(int(g['season']) for g in games if g['game_type']=='REG' and g['home_score'])
    logs=records(games,[download(f'https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{y}.csv') for y in (year-1,year)])
    path=root/'nfl-games.json.gz'
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(gzip.compress(json.dumps(logs).encode()))
    os.replace(tmp,path)

def start(root):
    def run():
        while True:
            try:refresh(root)
            except Exception as exc:
                print('NFL game logs',type(exc).__name__,flush=True)
                time.sleep(1800)
            else:time.sleep(21600)
    threading.Thread(target=run,daemon=True,name='weekly-logs').start()

@lru_cache(maxsize=3)
def index(path,stamp):
    data=defaultdict(dict)
    for r in json.loads(gzip.decompress(path.read_bytes())):
        data[name(r['player_display_name'])][r['game_id'],r['player_id']]=r
    return {k:sorted(v.values(),key=lambda x:x['date']) for k,v in data.items()}

def load(root):
    p=root/'nfl-games.json.gz'
    if not p.exists():p=Path(__file__).with_name('nfl-games.json.gz')
    try:
        return index(p,p.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        fallback=Path(__file__).with_name('nfl-games.json.gz')
        if p==fallback:raise
        print('HELIX research cache invalid; using bundled history',type(exc).__name__,flush=True)
        return index(fallback,fallback.stat().st_mtime_ns)

def sample(series,m,ctx,now,ref):
    field,allowed=FIELDS[series]
    player=m.get('yes_sub_title','').partition(':')[0].strip()
    cutoff=dt.datetime.fromtimestamp(min(now,ref or now),ET).date().isoformat()
    rows=[r for r in ctx.get('logs',{}).get(name(player),[]) if r['date']<cutoff]
    if not rows or len({r['player_id'] for r in rows})!=1:return None
    last=rows[-1]
    team={'LA':'LAR','JAX':'JAC','WSH':'WAS'}.get(last['team'],last['team'])
    if last['position'] not in allowed or not m['ticker'].split('-')[2].startswith(team):return None
    rows=[r for r in rows if r['position']==last['position'] and field in r][-32:]
    if len(rows)<8:return None
    target=float(m['floor_strike'])
    wins=sum(r[field]>target for r in rows)
    return dict(player=player,position=last['position'],hits=wins,games=len(rows),
                estimate=(wins+1)/(len(rows)+2),minimum=target+.5)

_cache={}
_guard=threading.Lock()
def schedule(path,now):
    # One request per league per cache period, including when several prop series run together.
    with _guard:
        lock=_cache.setdefault(('lock',path),threading.Lock())
    with lock:
        stamp,events=_cache.get(path,(0,[]))
        if 0<=time.time()-stamp<120:return events
        if time.monotonic()<_cache.get(('retry',path),0):return []
        date=dt.datetime.fromtimestamp(now,ET).date()
        events=[]
        dates=(date-dt.timedelta(days=1)).strftime('%Y%m%d')+'-'+(date+dt.timedelta(days=7)).strftime('%Y%m%d')
        success=False
        for host in ('site.api.espn.com','site.web.api.espn.com'):
            for params in ({'dates':dates,'limit':1000},{'dates':date.strftime('%Y%m%d')},{}):
                try:
                    response=requests.get('https://'+host+'/apis/site/v2/sports/'+path+'/scoreboard',
                        params=params,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json'},timeout=(4,10))
                    response.raise_for_status()
                    data=response.json()['events']
                    if not isinstance(data,list):raise ValueError('Invalid events')
                    success=True
                    if data:
                        events=data
                        break
                except (requests.RequestException,ValueError,KeyError) as exc:
                    resp=getattr(exc,'response',None)
                    print('Schedule',path,host,type(exc).__name__,getattr(resp,'status_code',None),flush=True)
            if events:break
        if not success:
            # Do not refresh the age of a failed response or use stale schedules for orders.
            _cache.pop(path,None)
            _cache[('retry',path)]=time.monotonic()+30
            return []
        _cache.pop(('retry',path),None)
        _cache[path]=(time.time(),events)
        return events

def kickoff(m,ctx):
    key=m['event_ticker'].split('-')[-1]
    nfl=m['event_ticker'].startswith('KXNFL')
    matches=set()
    for game in ctx.get('events',[]):
        try:
            status=game['status']['type']
            if status['state']!='pre' or status.get('name') not in (None,'STATUS_SCHEDULED'):continue
            for contest in game['competitions']:
                teams=[r['team']['abbreviation'].upper() for r in contest['competitors']]
                if nfl:teams=[{'JAX':'JAC','WSH':'WAS','LA':'LAR'}.get(t,t) for t in teams]
                if len(teams)!=2 or not any(key.endswith(''.join(x)) for x in (teams,teams[::-1])):continue
                t=history.timestamp(contest.get('date') or game['date'])
                day=dt.datetime.fromtimestamp(t,ET).strftime('%y%b%d').upper()
                if key.startswith(day):matches.add(t)
        except (KeyError,ValueError,TypeError,AttributeError):continue
    return next(iter(matches)) if len(matches)==1 else None

def countdown(rows,windows,now):
    next_by_series={}
    for r in rows:
        if not r.get('ref'):continue
        left=r['ref']-now
        lo,hi=windows[r['category']]
        state='opens in '+str(math.ceil(left-hi))+'s' if left>hi else ('open, closes in '+str(math.ceil(left-lo))+'s' if left>=lo else 'closed')
        rank=(left<lo,max(0,left-hi),abs(left-lo))
        s=r['series']
        if s not in next_by_series or rank<next_by_series[s][0]:next_by_series[s]=(rank,state)
    return ' | '.join(s+' '+v[1] for s,v in sorted(next_by_series.items(),key=lambda x:x[1][0])[:12])
