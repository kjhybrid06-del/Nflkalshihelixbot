from bot import Kalshi,DB_PATH
from research import Research
from pathlib import Path
if __name__=='__main__':
 r=Research(str(Path(DB_PATH).with_name('research.sqlite3')))
 for endpoint,field,params in [('markets','markets',{'status':'open'}),('historical/markets','markets',{}),('historical/trades','trades',{})]:
  try: print(endpoint,r.collect(Kalshi(),endpoint,field,params=params))
  except Exception as e: print(endpoint,'FAILED',type(e).__name__,str(e))
 print(r.summary())
