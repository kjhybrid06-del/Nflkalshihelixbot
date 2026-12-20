import game619
"""Continuous public discovery and scoring. Only the main worker can place orders."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import json
import math
from pathlib import Path
import sqlite3
import threading
import time

import requests

import evidence619 as ev
import online619
import market_models as models
import signals619 as signals


class Reader:
    def __init__(self,base):
        self.base=base
        self.lock=threading.Lock()
        self.local=threading.local()
        self.next_read=0

    def get(self,path,**params):
        if not hasattr(self.local,'http'):
            self.local.http=requests.Session()
        tag=params.get('series_ticker',path.split('/')[0])
        for attempt in (1,2):
            while True:
                with self.lock:
                    delay=self.next_read-time.monotonic()
                    if delay<=0:
                        self.next_read=time.monotonic()+.25
                        break
                if delay>4:
                    raise PublicCooldown()
                time.sleep(delay)
            try:
                r=self.local.http.get(self.base+'/'+path,params=params,timeout=(4,8))
            except (requests.Timeout,requests.ConnectionError) as exc:
                print('HELIX GET',tag,type(exc).__name__,'attempt',attempt,flush=True)
                if attempt==2:raise
                time.sleep(.8)
                continue
            code=r.status_code
            if code>=400:
                wait=0.8
                header=r.headers.get('Retry-After')
                if header:
                    try:wait=max(wait,int(header))
                    except ValueError:
                        from email.utils import parsedate_to_datetime
                        try:wait=max(wait,parsedate_to_datetime(header).timestamp()-time.time())
                        except (ValueError,TypeError,OverflowError):pass
                if code==429:
                    wait=max(wait,5)
                    with self.lock:
                        self.next_read=max(self.next_read,time.monotonic()+wait)
                retry=attempt==1 and code in (408,500,502,503,504) and wait<=3
                print('HELIX GET',tag,'HTTP',code,'attempt',attempt,'retry',retry,
                      'cooldown_s',round(wait,1) if code==429 else 0,flush=True)
                if retry:
                    time.sleep(wait)
                    continue
            r.raise_for_status()
            return r.json()


class PublicCooldown(RuntimeError):
    """Deferred until a later scan after a rate limit."""


def ranked(rows):
    return sorted((r for r in rows if r['net'] is not None),
                  key=lambda r:(r['net'],r['conservative'],r['ticker'],r['side']),reverse=True)


class Universe:
    def __init__(self,path,base,reserve,reader=None):
        self.path=Path(path).resolve()
        self.root=self.path.parent
        self.reader=reader or Reader(base)
        self.reserve=reserve
        self.catalog={}
        self.updated=0
        self.turn=0
        self.error_lock=threading.Lock()
        self.cursors={}
        self.current=((),{},0,0)
        self.report='Discovery starting'
        self.errors=Counter()
        self.causes=Counter()
        self.pools=defaultdict(list)
        self.events=[]
        self.priority=[]
        self.review_report='No completed review'
        self.paper_report='Paper learner starting'

    def fail(self,source,exc):
        response=getattr(exc,'response',None)
        kind='HTTP '+str(response.status_code) if response is not None else type(exc).__name__
        with self.error_lock:
            self.errors[source]+=1
            self.causes[kind]+=1
        if isinstance(exc,sqlite3.Error):
            import traceback
            frame=traceback.extract_tb(exc.__traceback__)[-1]
            import shutil
            try:free=shutil.disk_usage(self.root).free//1048576
            except OSError:free='unknown'
            code=getattr(exc,'sqlite_errorname','unknown')
            self.report=f'HELIX database {code} {Path(frame.filename).name}:{frame.lineno} free_MiB={free}'
            print(self.report,flush=True)
        print('HELIX public read',source,kind,flush=True)

    def discover(self,now):
        if not self.catalog or now-self.updated>=21600:
            raw=self.reader.get('series')['series']
            self.catalog={r['ticker']:r for r in raw if (not r.get('ticker','').startswith('KXNFL') or r['ticker'] in models.PROPS) and models.TICKER.fullmatch(r.get('ticker',''))}
            self.pools=defaultdict(list)
            for r in self.catalog.values():
                self.pools[models.lane(r)].append(r['ticker'])
            self.updated=now
        try:
            if not self.events:
                page=self.page('events','events',dict(status='open',limit=200))
                for e in page:
                    sym=e.get('series_ticker')
                    if sym in self.catalog and models.stock(e):
                        self.catalog[sym]=dict(self.catalog[sym],title=e.get('title',''),category='Financials')
                        if sym not in self.pools['stock prices']:self.pools['stock prices'].append(sym)
                self.events=list(dict.fromkeys(e['series_ticker'] for e in page if e.get('series_ticker') in self.catalog))
        except Exception as exc:self.fail('events',exc)
        selected=['KXBTC15M','KXETH15M']
        selected.extend(s for s in models.PROPS if s.startswith('KXNFL'))
        for cat,core in models.LANES.items():
            if core:selected.append(core[self.turn%len(core)])
            pool=self.pools[cat]
            if pool:selected.append(pool[self.turn%len(pool)])
        selected.extend(self.priority[:8])
        selected.extend(self.events[:12])
        self.events=self.events[12:]
        self.turn+=1
        return [self.catalog[s] for s in dict.fromkeys(selected) if s in self.catalog]

    def page(self,key,path,params):
        if self.cursors.get(key):params['cursor']=self.cursors[key]
        try:data=self.reader.get(path,**params)
        except Exception:
            self.cursors.pop(key,None)
            raise
        self.cursors[key]=data.get('cursor')
        return data[path]

    def scan_series(self,meta,stats):
        series=meta['ticker']
        markets=self.page(series,'markets',dict(series_ticker=series,status='open',limit=100))
        if not markets:return [],0,0
        try:ctx=models.context(meta,self.root,time.time())
        except Exception as exc:
            self.fail(series+'-research',exc)
            ctx={}
        if series in signals.SYMBOLS:
            try:ctx['spot']=signals.spot(series)
            except Exception as exc:self.fail(series+'-spot',exc)
        if series in game619.FIELDS:
            markets.sort(key=lambda m:float(m.get('floor_strike') or 0))
        rows=[]
        failures=0
        for m in markets:
            for side in ('yes','no'):
                try:
                    if series in game619.FIELDS and m.get('floor_strike') is None:continue
                    r=models.score(models.event_fee(meta,m),m,ctx,side,time.time(),self.reserve,stats)
                    if r:rows.append(r)
                except (TypeError,ValueError,KeyError,AttributeError,ArithmeticError):
                    failures+=1
        return rows,len(markets),failures

    def calibration(self):
        result={}
        if not self.path.exists():return result
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=2)
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='samples'").fetchone():return result
            for s,side,bucket,n,w in db.execute("""SELECT series,side,bucket,count(win),sum(win)
                FROM samples WHERE win IS NOT NULL GROUP BY series,side,bucket"""):
                result[s,side,bucket]=n,w
        finally:db.close()
        return result

    def cycle(self,db):
        self.errors=Counter()
        self.causes=Counter()
        now=time.time()
        selected=self.discover(now)
        rows=[]
        counts=defaultdict(Counter)
        with ThreadPoolExecutor(max_workers=6,thread_name_prefix='market') as pool:
            jobs={pool.submit(self.reader.get,'markets/'+t):t for t in db.due(now)}
            for job in as_completed(jobs):
                ticker=jobs[job]
                try:
                    market=job.result()['market']
                except Exception as exc:
                    self.fail('settlement_fetch',exc)
                    market={}
                try:
                    db.settle(ticker,market,time.time())
                except sqlite3.Error:
                    self.current=((),{},0,0)
                    raise
                except (ValueError,TypeError,KeyError,AttributeError) as exc:
                    self.fail('settlement_payload',exc)
            cutoff=time.time()
            evidence=db.stats(cutoff)
            prior=self.calibration()
            def stats(group):
                record=evidence.get(group,ev.EMPTY)
                _,s,_,variant,side,bucket,*_=json.loads(group)
                # Crypto samples already include recent outcomes. Never add them twice.
                if variant=='spot':
                    return (*prior.get((s,side,bucket),(0,0)),*record[2:])
                return record
            stats.experts={k:json.loads(v) for k,v in db.db.execute('SELECT k,data FROM expert_states')}
            jobs={pool.submit(self.scan_series,m,stats):m for m in selected}
            for job in as_completed(jobs):
                meta=jobs[job]
                category=models.lane(meta)
                counts[category]['queried']+=1
                try:
                    scores,total,failures=job.result()
                    counts[category].update(markets=total,scored=len(scores),invalid=failures)
                    rows.extend(scores)
                except Exception as exc:self.fail(meta['ticker'],exc)
        if getattr(self,"production",False):
            import operations619
            for r in rows:
                if r["eligible"] and not operations619.certified(r,self.reader.base,"buy",time.time()):
                    r.update(eligible=False,reason="forward_review_or_model_missing")
        rows.sort(key=lambda r:(r['series'], r['target'] if r.get('player_stats') else 0,r['ticker'],r['side']))
        nearest={}
        for r in rows:
            if r['learn'] or r['reason']=='outside_window':
                delay=r['ref']-time.time()-models.WINDOW[r['category']][1]
                if delay<=90:nearest[r['series']]=min(nearest.get(r['series'],999),abs(delay))
        self.priority=sorted(nearest,key=nearest.get)
        db.record(rows,time.time())
        # Each evidence event gets one representative within each cohort.
        next_review=db.start+((int(cutoff-db.start)//ev.PERIOD)+1)*ev.PERIOD
        review=db.db.execute('SELECT count(*),coalesce(sum(n),0),coalesce(sum(enabled),0) FROM reviews85 WHERE end=? AND cohort!=?',(next_review-ev.PERIOD,'__done__')).fetchone()
        pending,settled=db.db.execute('SELECT count(*)-count(resolved),count(win) FROM observations').fetchone()
        self.review_report=(f'Forward ledger {settled} binary settlements, {pending} pending. '
                            f'Last complete 14 days: {review[0]} groups, {review[1]} shadow outcomes incl. unresolved, '
                            f'{review[2]} passed review. Fixed 85%.')
        self.paper_report=online619.report(db.db)
        ranked_rows=ranked(rows)
        self.current=(tuple(ranked_rows),stats,cutoff,next_review)
        lines=[f"UTC {dt.datetime.fromtimestamp(cutoff,dt.timezone.utc):%m-%d %H:%M} | catalog {len(self.catalog)} | failures {sum(self.errors.values())}",
               'Each lane shows series queried / open contracts / sides scored / qualified']
        for name in models.LANES:
            c=counts[name]
            eligible=sum(r['eligible'] for r in rows if r['category']==name)
            lines.append(f"{name} {c['queried']}/{c['markets']}/{c['scored']}/{eligible}")
        lines.append(f"14-day review {dt.datetime.fromtimestamp(next_review,dt.timezone.utc):%Y-%m-%d %H:%M UTC} | review passes {sum(v[-1] for v in evidence.values())}")
        lines.append(self.review_report)
        reasons=dict(Counter(r['reason'] for r in rows))
        lines.insert(1,'Read failures '+str(dict(self.causes))+' | Reasons '+str(reasons))
        print('HELIX scan details',json.dumps(dict(failures=dict(self.causes),reasons=reasons,
              invalid=sum(c['invalid'] for c in counts.values()))),flush=True)
        lines.append('Top estimates including blocked research')
        for r in ranked_rows[:5]:
            lines.append(f"{r['ticker']} {r['side']} p={r['probability']:.1%} net={r['net']:+.2f}¢ {r['reason']}")
        lines.insert(1,'Entry windows '+game619.countdown(rows,models.WINDOW,time.time()))
        players=sorted((r for r in rows if r.get('player_stats') and r['side']=='yes'),
            key=lambda r:(r['series']=='KXNFLRECYDS',r['target'], -r['probability']))
        for r in reversed(players[:4]):
            info=r['player_stats']
            lines.insert(2,f"{r['ticker']} {info['hits']}/{info['games']} historical, estimate {r['probability']:.1%} • research")
        self.report='\n'.join(lines)[:3700]
        print('HELIX discovery',len(selected),'series',len(rows),'scores',sum(r['eligible'] for r in rows),'eligible',flush=True)
        return rows

    def candidates(self):
        rows,stats,cutoff,expiry=self.current
        now=time.time()
        if now>=expiry or not 0<=now-cutoff<60:return
        for r in rows:
            if not r['eligible'] or not 0<=now-r['observed']<60:continue
            lo,hi=models.WINDOW[r['category']]
            if not r['ref'] or not lo<=r['ref']-now<=hi:continue
            yield (r['net'],r['ticker'],r['side'],int(r['price']),r['series'],r,r['n'],r['wins'])

    def check(self,api,p,m):
        """Reconfirm a currently qualified snapshot against live terms, book and evidence."""
        r=p['signal']
        rows,stats,cutoff,expiry=self.current
        now=time.time()
        if (now>=expiry or not 0<=now-cutoff<60 or not 0<=now-r['observed']<60 or
                not r['eligible'] or r not in rows or r['ticker']!=p['ticker'] or
                r['side']!=p['outcome'] or r['qty']!=p['qty'] or r['series']!=p['auto_series']):
            raise ValueError('No current model approval')
        meta=api.call('GET','series/'+r['series'])['series']
        if getattr(self,'production',False):
            event=api.call('GET','events/'+r['event'])['event']
            if event['event_ticker']!=r['event'] or event['series_ticker']!=r['series']:raise ValueError('Event mismatch')
            meta=models.event_fee(meta,event)
            if models.fee(meta,p['qty'],p['price'])!=r['fees']:
                raise ValueError('Event fee changed')
        ctx=models.context(meta,self.root,now)
        if r['series'] in signals.SYMBOLS:ctx['spot']=signals.spot(r['series'])
        book=signals.book(api,p['ticker'],p['outcome'])
        if book['ask']!=p['price'] or book['depth']<p['qty']:
            raise ValueError('Book no longer executable')
        live=dict(m)
        live[p['outcome']+'_bid_dollars']=book['bid']/100
        live[p['outcome']+'_ask_size_fp']=book['depth']
        check=models.score(meta,live,ctx,p['outcome'],time.time(),self.reserve,stats)
        if (not check or not check['eligible'] or self.current[2]!=cutoff or check['digest']!=r['digest']
                or check['group']!=r['group'] or check['price']!=p['price']
                or time.time()-p['created']>30 or time.time()>=expiry):
            raise ValueError('Revalidation failed')

    def start(self):
        def run():
            db=None
            failures=0
            while True:
                started=time.monotonic()
                try:
                    if db is None:db=ev.Ledger(self.root/'helix-models.sqlite3',time.time())
                    self.cycle(db)
                except Exception as exc:
                    self.current=((),{},0,0)
                    self.report='Discovery failed: '+type(exc).__name__
                    self.fail('cycle',exc)
                    if isinstance(exc,sqlite3.Error) and db is not None:
                        try:db.db.close()
                        finally:db=None
                    failures=min(6,failures+1)
                else:failures=0
                time.sleep(max(2,15-(time.monotonic()-started),min(120,2**failures) if failures else 0))
        threading.Thread(target=run,name='public-discovery',daemon=True).start()
