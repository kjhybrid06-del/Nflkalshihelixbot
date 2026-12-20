"""Offline Dec 20 research from point-in-time public snapshots. Never authorizes orders."""
import csv,json,gzip,statistics as st,datetime as dt,re
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

def norm(s):
    return re.sub('(jr|iii|ii|sr)$','',re.sub('[^a-z]','',s.lower()))

def build(root):
    def read(name):return json.loads((root/name).read_text())
    games={}
    for e in read('games619')['events']:
        teams=e['shortName'].replace('WSH','WAS').replace('JAX','JAC').split(' @ ')
        kick=dt.datetime.fromisoformat(e['date']).astimezone(ZoneInfo('America/Chicago'))
        games[''.join(teams)]=(teams,kick.strftime('%H:%M'), 'early' if kick.hour<14 else 'afternoon' if kick.hour<18 else 'evening')
    logs=defaultdict(list); prev=defaultdict(list)
    for name,table in [('stats619',logs),('prev619',prev)]:
        with (root/name).open() as f:
            for r in csv.DictReader(f):
                if r['season_type']=='REG' and (name=='prev619' or int(r['week'])<15):
                    table[norm(r['player_display_name'])].append(r)
    injuries={norm(r['athlete']['displayName']):r['status'] for t in read('inj619')['injuries'] for r in t['injuries'] if r.get('athlete',{}).get('displayName')}
    ng={}
    for kind,field in [('passing','avg_time_to_throw'),('rushing','rush_yards_over_expected_per_att'),('receiving','avg_separation')]:
        with gzip.open(root/'ng619'/(kind+'.csv.gz'),'rt') as f:
            for r in csv.DictReader(f):
                if r['season']=='2026' and r['week']=='0' and r['season_type']=='REG':
                    ng[kind,r['player_gsis_id']]=field+'='+r[field]
    from functools import lru_cache
    @lru_cache(None)
    def defense(opp,position,metric):
        bygame=defaultdict(float)
        for group in logs.values():
            for r in group:
                if r['opponent_team']=={'LAR':'LA','JAC':'JAX'}.get(opp,opp) and r['position']==position:
                    bygame[r['game_id']]+=float(r[metric] or 0)
        return bygame
    rows=[];hits={}
    for s,metric,pos,load in [('PASSYDS','passing_yards',['QB'],'attempts'),('RSHYDS','rushing_yards',['RB'],'carries'),('REC','receptions',['WR','TE'],'targets'),('RECYDS','receiving_yards',['WR','TE'],'targets')]:
        for m in read('KXNFL'+s):
            game=m['event_ticker'].split('26DEC20')[-1]
            if game not in games:continue
            teams,kick,window=games[game]
            player=m['yes_sub_title'].split(':')[0]; k=norm(player)
            data=sorted(logs[k],key=lambda r:int(r['week']))
            if not data or len(set(r['player_id'] for r in data))!=1:continue
            last=data[-1];team={'LA':'LAR','JAX':'JAC'}.get(last['team'],last['team'])
            if team not in teams or last['position'] not in pos:continue
            opp=teams[1-teams.index(team)]
            def val(r,key=metric):return float(r[key] or 0)
            values=list(map(val,data)); target=float(m['floor_strike'])+.5
            old=[val(r) for r in prev[k] if r['player_id']==last['player_id']]
            bygame=defense(opp,last['position'],metric)
            series={r['game_id']:int(val(r)>=target) for r in data}
            hits[m['ticker']]=series
            if target>st.median(values):continue
            rows.append(dict(window=window,central=kick,game=game,player=player,position=last['position'],metric=metric,
              minimum=target,ask=m['yes_ask_dollars'],games=len(data),hit=round(st.mean(series.values()),4),
              mean=round(st.mean(values),2),median=st.median(values),last5=round(st.mean(values[-5:]),2),
              prior=round(st.mean(old),2) if old else '',workload=load,load5=round(st.mean([val(r,load) for r in data[-5:]]),2),
              opponent_position_total_per_game=round(st.mean(bygame.values()),2) if bygame else '',
              ngs=ng.get(('receiving' if load=='targets' else metric.split('_')[0],last['player_id']),''),
              injury=injuries.get(k,'unknown'),ticker=m['ticker']))
    rows.sort(key=lambda x:(x['central'],-x['hit'],-x['games'],x['player']))
    with open('sunday.csv','w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    for slot in ['early','afternoon','evening']:print(slot,len(set(r['player'] for r in rows if r['window']==slot)))
    with open('combinations.csv','w') as f:
        w=csv.writer(f);w.writerow(['ticker','legs','shared_games','joint_hit_rate','independence_estimate','difference'])
        for m in read('combo619')['markets']:
            legs=m.get('mve_selected_legs') or []
            if len(legs)<2 or m.get('allowed_leg_misses',0) or any(l['market_ticker'] not in hits for l in legs):continue
            shared=set.intersection(*(set(hits[l['market_ticker']]) for l in legs))
            if not shared:continue
            import math
            outcomes=[[hits[l['market_ticker']][g]==int(l['side']=='yes') for g in shared] for l in legs]
            joint=st.mean(all(a) for a in zip(*outcomes)); independent=math.prod(map(st.mean,outcomes))
            w.writerow([m['ticker'],json.dumps(legs),len(shared),joint,independent,joint-independent])
if __name__=='__main__':
    import sys
    build(Path(sys.argv[1]))
