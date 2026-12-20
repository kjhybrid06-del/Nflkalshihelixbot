"""Read-only multi-market research. Sources are best-effort, not licensed live feeds."""
import os,time,threading,math,json
from pathlib import Path
import requests
from research import Research,brier
ROOT=Path(os.getenv('HELIX_DB_PATH','/data/helix.sqlite3')).parent
SPORTS={'nfl':'football/nfl','ncaaf':'football/college-football','nba':'basketball/nba','wnba':'basketball/wnba','ncaab':'basketball/mens-college-basketball','ncaaw':'basketball/womens-college-basketball','mlb':'baseball/mlb','nhl':'hockey/nhl','soccer':'soccer/eng.1','mls':'soccer/usa.1','nascar':'racing/nascar-premier','f1':'racing/f1','ufc':'mma/ufc','boxing':'boxing/boxing','golf':'golf/pga','tennis':'tennis/atp','wta':'tennis/wta'}
SYMBOLS='SPY QQQ DIA IWM AAPL MSFT NVDA AMZN GOOGL META TSLA BTC-USD ETH-USD SOL-USD GC=F SI=F CL=F ^GSPC ^NDX ^IXIC ^DJI'.split()
def archive():
 ROOT.mkdir(parents=True,exist_ok=True)
 return Research(str(ROOT/'intelligence.sqlite3'))
def fetch(url,params=None):
 r=requests.get(url,params=params,timeout=30,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json'});r.raise_for_status();return r.json()
def fetch_scoreboard(path):
 errors=[]
 for host in ('site.api.espn.com','site.web.api.espn.com'):
  try:
   data=fetch('https://'+host+'/apis/site/v2/sports/'+path+'/scoreboard')
   if not isinstance(data.get('events'),list):raise ValueError('Missing events list')
   return data
  except (requests.RequestException,ValueError) as exc:errors.append(exc)
 raise errors[-1]

def indicators(prices):
 p=[float(x) for x in prices if x is not None and float(x)>0]
 if len(p)<21:raise ValueError('Insufficient history')
 returns=[b/a-1 for a,b in zip(p,p[1:])][-20:]; avg=sum(returns)/len(returns)
 return {'close':p[-1],'sma20':sum(p[-20:])/20,'momentum20':p[-1]/p[-21]-1,'daily_volatility20':math.sqrt(sum((x-avg)**2 for x in returns)/len(returns))}
def cycle(api):
 r=archive()
 def job(name,fn):
  try: fn();r.save('status',name,{'ok':True})
  except Exception as e:
   response=getattr(e,'response',None)
   r.save('status',name,{'ok':False,'error':type(e).__name__,'http_status':response.status_code if response is not None else None})
 for endpoint,field,params in [('markets','markets',{'status':'open'}),('historical/markets','markets',{}),('historical/trades','trades',{})]:
  job(endpoint,lambda e=endpoint,f=field,p=params:r.collect(api,e,f,pages=5,params=p))
 for name,path in SPORTS.items():
  def sport(n=name,p=path):
   data=fetch_scoreboard(p);r.save('sports',n,data)
  job(name,sport)
 for symbol in SYMBOLS:
  def finance(s=symbol):
   from urllib.parse import quote
   data=fetch('https://query1.finance.yahoo.com/v8/finance/chart/'+quote(s,safe=''),{'range':'5y','interval':'1d'})
   result=data['chart']['result'][0]; prices=result['indicators']['quote'][0]['close'];r.save('prices',s,data);r.save('indicators',s,indicators(prices))
  job(symbol,finance)
 r.db.close()
def start(api_factory):
 def loop():
  delay=30
  while True:
   try:cycle(api_factory())
   except Exception as e:
    print('Research cycle failed:',type(e).__name__,flush=True)
    time.sleep(delay);delay=min(900,delay*2)
   else:
    delay=30;time.sleep(21600)
 threading.Thread(target=loop,daemon=True,name='intelligence').start()
def summary():
 r=archive()
 try:return r.summary()
 finally:r.db.close()
