"""Optional external proxies. These are never used as settlement labels."""
import datetime as dt
from functools import lru_cache
import math
import time
from statistics import NormalDist
import requests

CITIES={'KXHIGHNY':(40.7789,-73.9692,'America/New_York'),
        'KXHIGHDEN':(39.856,-104.674,'America/Denver'),
        'KXHIGHCHI':(41.786,-87.752,'America/Chicago'),
        'KXHIGHMIA':(25.795,-80.287,'America/New_York')}


@lru_cache(maxsize=24)
def weather(series,hour):
    lat,lon,tz=CITIES[series]
    r=requests.get('https://api.open-meteo.com/v1/forecast',params={
        'latitude':lat,'longitude':lon,'daily':'temperature_2m_max',
        'temperature_unit':'fahrenheit','timezone':tz},timeout=6)
    r.raise_for_status()
    data=r.json()
    if data['daily_units']['temperature_2m_max']!='°F':raise ValueError('Unexpected temperature units')
    daily=data['daily']
    return {dt.date.fromisoformat(d).strftime('%y%b%d').upper():float(t)
            for d,t in zip(daily['time'],daily['temperature_2m_max']) if t is not None}


def temperature(m,highs):
    value=highs.get(m['event_ticker'].split('-')[-1])
    if value is None:return None
    dist=NormalDist(value,4)
    lo,hi=m.get('floor_strike'),m.get('cap_strike')
    if m['strike_type']=='greater' and lo is not None:return 1-dist.cdf(lo+.5)
    if m['strike_type']=='less' and hi is not None:return dist.cdf(hi-.5)
    if m['strike_type']=='between' and lo is not None and hi is not None:
        return dist.cdf(hi+.5)-dist.cdf(lo-.5)
    return None


def basketball(name,stat,events,threshold):
    means=set()
    for game in events:
        if game.get('status',{}).get('type',{}).get('state')!='pre':continue
        for contest in game.get('competitions',[]):
            for team in contest.get('competitors',[]):
                for data in team.get('leaders',[]):
                    if data.get('name')!=stat+'PerGame':continue
                    for leader in data.get('leaders',[]):
                        if leader['athlete']['displayName'].casefold()==name:
                            means.add(float(leader['value']))
    if len(means)!=1:return None
    mean=means.pop()
    if not 0<mean<100:return None
    return 1-NormalDist(mean,math.sqrt(mean)*1.4).cdf(threshold)
