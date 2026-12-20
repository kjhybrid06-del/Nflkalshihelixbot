"""Only controlled reason codes, public tickers and numeric facts leave the worker."""
from contextlib import contextmanager
from collections import deque
import datetime as dt
import json
import math
from pathlib import Path
import re
import time
import requests


class Rejection(ValueError):
    def __init__(self, code, **facts):
        self.code = code
        self.facts = facts
        super().__init__(code)


@contextmanager
def stage(name):
    try:
        yield
    except Exception as exc:
        if not hasattr(exc, 'helix_stage'):
            exc.helix_stage = name
        raise


def classify(exc):
    if isinstance(exc, Rejection):
        return exc.code
    for cls, code in ((requests.Timeout,'timeout'), (requests.HTTPError,'http_error'),
                      (requests.ConnectionError,'connection_failed'), (KeyError,'missing_field'),
                      (IndexError,'missing_element'), (ArithmeticError,'invalid_arithmetic'),
                      (TypeError,'invalid_type'), (ValueError,'invalid_value')):
        if isinstance(exc,cls):
            return code
    return 'operation_failed'


def line_number(exc):
    tb = exc.__traceback__
    location = ''
    while tb:
        file = Path(tb.tb_frame.f_code.co_filename).name
        if file in ('autonomous.py','bot.py','signals619.py','history.py','decision.py'):
            location = f'{file}:{tb.tb_lineno}'
        tb = tb.tb_next
    return location


class Diagnostics:
    def __init__(self):
        self.recent = deque(maxlen=15)
        self.alerts = deque(maxlen=3)
        self.last_alert = 0
        self.last = {}

    def record(self, stage, reason=None, ticker='', side='', exc=None, alert=False, **facts):
        if exc is not None:
            stage = getattr(exc,'helix_stage',stage)
            reason = classify(exc)
            if isinstance(exc,Rejection):
                facts.update(exc.facts)
            if isinstance(exc,requests.HTTPError) and exc.response is not None:
                facts['http'] = exc.response.status_code
        if not isinstance(ticker,str) or not re.fullmatch(r'[A-Z0-9-]{3,120}',ticker):
            ticker = '-'
        side = side if side in ('yes','no') else '-'
        facts = {k:round(v,6) for k,v in facts.items()
                 if type(v) in (int,float) and abs(v)<1e15 and math.isfinite(v)}
        now = time.time()
        stamp = dt.datetime.fromtimestamp(now,dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        event = dict(utc=stamp,stage=stage,reason=reason,ticker=ticker,side=side,**facts)
        if exc is not None:
            event.update(error=type(exc).__name__,at=line_number(exc))
        text = f'{stamp} {ticker} {side} {stage} / {reason}'
        if exc is not None:
            text += f" ({event['error']} {event['at']})"
        text += ''.join(f' {k}={v}' for k,v in facts.items())
        key = stage,reason,ticker,side
        if now-self.last.get(key,-1e12)>=60:
            self.last = {k:v for k,v in self.last.items() if now-v<60}
            self.last[key] = now
            print(json.dumps({'helix_scan':event},allow_nan=False),flush=True)
            self.recent.appendleft(text)
            if alert and now-self.last_alert>=300:
                self.alerts.append(text)
                self.last_alert=now
        return text

    def report(self):
        return ('Recent scan events, newest first (UTC)\n'+'\n'.join(self.recent))[:3800]
