"""Forward calibration from Kalshi quotes and subsequent binary settlements."""
import datetime as dt
import os
import re
import time
from decimal import Decimal as D

import decision
import history
import signals619 as signals
import requests

SERIES = tuple(dict.fromkeys(s.strip().upper() for s in
    os.getenv('HELIX_AUTO_SERIES', 'KXBTC15M,KXETH15M').split(',')))
if not all(re.fullmatch('[A-Z0-9]+', s) for s in SERIES):
    raise ValueError('Invalid HELIX_AUTO_SERIES')


def position(row):
    return D(str(row.get('position_fp', row.get('position'))))


def eligible(m, series):
    event = m.get('event_ticker', '')
    ticker = m.get('ticker', '')
    if (m.get('status') != 'active' or not m.get('rules_primary')
            or not event.startswith(series + '-') or not ticker.startswith(event + '-')
            or not re.fullmatch('[A-Z0-9-]{3,120}', ticker)):
        return False
    close = dt.datetime.fromisoformat(m['close_time'].replace('Z', '+00:00'))
    return close.tzinfo is not None and 120 <= close.timestamp() - time.time() <= 300


def fees_supported(api, series):
    data = api.call('GET', 'series/' + series)['series']
    return (data['ticker'] == series and data['fee_type'] in
            ('quadratic', 'quadratic_with_maker_fees')
            and D(str(data['fee_multiplier'])) == 1)


class Scanner:
    def __init__(self, helix, quote, reserve):
        self.h = helix
        self.api = helix.api
        self.db = helix.store.con
        self.quote = quote
        self.reserve = reserve
        self.mode = 'off'
        self.summary = 'No scan yet'
        self.monitor = 'No position scan yet'
        self.latest = {}
        self.progress = 'No snapshot loaded'
        self.db.execute("""CREATE TABLE IF NOT EXISTS samples(
            event TEXT, side TEXT, ticker TEXT, series TEXT, bucket INTEGER,
            due REAL, win INTEGER, PRIMARY KEY(event,side))""")
        self.db.execute('CREATE INDEX IF NOT EXISTS calibration ON samples(series,side,bucket,win)')
        self.db.execute('CREATE INDEX IF NOT EXISTS samples_ticker ON samples(ticker)')
        self.db.execute('CREATE INDEX IF NOT EXISTS pending_samples ON samples(win,due)')

    def status(self):
        from prediction import lower
        lines = [f'Auto {self.mode} | 85% Wilson minimum | 100 settlements/group | $2 cap',
                 self.progress, self.summary, self.monitor, *self.latest.values()]
        for series in SERIES:
            rows = self.db.execute("""SELECT side,bucket,count(win),coalesce(sum(win),0),
                    count(*)-count(win) FROM samples WHERE series=? GROUP BY side,bucket""",
                    (series,)).fetchall()
            ready = [(s,b,n,w) for s,b,n,w,_ in rows if n>=100]
            qualified = [(s,b,n,w) for s,b,n,w in ready if lower(w,n)>=.85]
            lines.append(f'{series} | {sum(r[2] for r in rows)} settled sides, '
                         f'{sum(r[4] for r in rows)} pending | {len(ready)}/40 groups at 100+, '
                         f'{len(qualified)} meet Wilson before price/fees')
            for side in ('yes','no'):
                counts = {b:n for s,b,n,_,_ in rows if s==side}
                lines.append(f'{side} 5¢ buckets from 0 to 95¢: '+
                             ' '.join(str(counts.get(i,0)) for i in range(20)))
        return '\n'.join(lines)

    def settle(self):
        rows = self.db.execute("""SELECT DISTINCT ticker FROM samples
            WHERE win IS NULL AND due<=? ORDER BY due LIMIT 4""", (time.time(),)).fetchall()
        for ticker, in rows:
            self.db.execute('UPDATE samples SET due=? WHERE ticker=?', (time.time()+600, ticker))
            m = self.api.market(ticker)
            if m.get('settlement_ts') and history.timestamp(m['settlement_ts']) >= time.time():
                continue
            if m['ticker'] == ticker and m['status'] == 'finalized' and m.get('result') in ('yes','no'):
                self.db.execute('UPDATE samples SET win=(side=?) WHERE ticker=?', (m['result'], ticker))

    def candidates(self):
        self.settle()
        for series in SERIES:
            markets = self.api.call('GET', 'markets', params={
                'series_ticker':series, 'status':'open', 'limit':100})['markets']
            for m in markets:
                if not eligible(m, series):
                    continue
                ticker, event = m['ticker'], m['event_ticker']
                for side in ('yes','no'):
                    try:
                        price = self.quote(m, side, 'buy')
                    except ValueError:
                        continue
                    bucket = price // 5
                    inserted = self.db.execute('INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,NULL)',
                                    (event, side, ticker, series, bucket, time.time()+360))
                    # Trade only on the observation used by the calibration population.
                    if inserted.rowcount != 1:
                        continue
                    wins,n = self.db.execute("""SELECT coalesce(sum(win),0),count(win)
                        FROM samples WHERE series=? AND side=? AND bucket=?""",
                        (series,side,bucket)).fetchone()
                    qty = 200//(price+self.reserve)
                    if not qty or n<100:
                        continue
                    try:
                        signal = signals.evaluate(self.api,m,series,side,price,wins,n,qty)
                    except (KeyError,ValueError,TypeError,ArithmeticError,RuntimeError,requests.RequestException) as exc:
                        self.latest[series,side] = f'{ticker} {side} skipped: {type(exc).__name__}'
                        continue
                    self.latest[series,side] = (
                        f"{ticker} {side} | n={n} | p={signal['probability']:.2%} | Wilson {signal['bound']:.2%} | "
                        f"net {signal['net']:+.2f}¢ incl. {signal['fees']}¢ fees and {signal['slippage']:.2f}¢ slip")
                    if signal['allowed']:
                        yield (signal['conservative'],ticker,side,price,series,signal,n,wins)

    def recheck(self,p,m):
        if p.get('target')!=float(m['floor_strike']):
            raise RuntimeError('Contract target changed')
        wins,n=self.db.execute("""SELECT coalesce(sum(win),0),count(win) FROM samples
            WHERE series=? AND side=? AND bucket=?""",
            (p['auto_series'],p['outcome'],p['price']//5)).fetchone()
        check=signals.evaluate(self.api,m,p['auto_series'],p['outcome'],p['price'],wins,n,p['qty'])
        if not check['allowed'] or time.time()-p['created']>30:
            raise RuntimeError('Stale or unqualified entry')

    def submit(self, ticker, side, action, qty, price, series, **details):
        import uuid
        pid = uuid.uuid4().hex
        self.h.store.new(pid, dict(ticker=ticker, outcome=side, action=action,
            qty=qty, price=price, max_cents=200, created=time.time(),
            cid=str(uuid.uuid4()), auto_series=series, **details))
        try:
            return [f'AUTO {action} {ticker} {side} x{qty} at {price}¢ limit\n' + self.h.approve(pid)]
        finally:
            self.db.execute("UPDATE proposals SET status='expired' WHERE id=? AND status='pending'", (pid,))

    def exit(self, positions):
        for ticker, row in positions.items():
            bought = self.db.execute("""SELECT json_extract(p.v,'$.auto_series'),
                json_extract(p.v,'$.outcome'),json_extract(s.reply,'$.fill_count')
                FROM proposals p JOIN submissions s ON p.id=s.proposal_id
                WHERE json_extract(p.v,'$.ticker')=? AND s.status='accepted'
                AND json_extract(p.v,'$.action')='buy' AND json_extract(p.v,'$.auto_series') IS NOT NULL""",
                (ticker,)).fetchone()
            if not bought or not bought[2]:
                continue
            series, side, filled = bought
            size = position(row)
            sold = self.db.execute("""SELECT json_extract(s.reply,'$.fill_count')
                FROM proposals p JOIN submissions s ON p.id=s.proposal_id
                WHERE json_extract(p.v,'$.ticker')=? AND s.status='accepted'
                AND json_extract(p.v,'$.action')='sell' AND json_extract(p.v,'$.auto_series') IS NOT NULL""",
                (ticker,)).fetchall()
            remaining = D(filled) - sum(D(r[0]) for r in sold)
            if remaining <= 0 or size != remaining * (1 if side=='yes' else -1) or size != int(size):
                continue
            m = self.api.market(ticker)
            if m['status'] != 'active':
                continue
            try:
                bid = self.quote(m, side, 'sell')
            except ValueError:
                continue
            if self.profitable(row,bid) and fees_supported(self.api,series):
                return self.submit(ticker,side,'sell',abs(int(size)),bid,series)
        return []

    @staticmethod
    def profitable(row,bid):
        basis = D(row['market_exposure_dollars'])
        fees = D(row['fees_paid_dollars'])
        return basis > 0 and fees >= 0 and abs(position(row))*(bid-2) >= (basis+fees)*100+1

    def scan(self):
        if self.mode == 'off':
            return []
        if self.mode == 'on':
            self.h.ready()
            a = self.h.account()
            positions = {r['ticker']:r for r in self.api.positions() if position(r)}
            self.monitor = f"Positions {len(positions)} | cash ${a['cash']/100:.2f} | available entry budget ${min(a['cash'],a['room'],a['daily_room'])/100:.2f}"
            result = self.exit(positions)
            if result:
                return result
        ranked = sorted(self.candidates(), reverse=True)
        self.summary = f'{len(ranked)} qualifying quotes'
        if self.mode != 'on' or not ranked:
            return []
        for _,ticker,side,price,series,signal,n,wins in ranked:
            qty = 200 // (price+self.reserve)
            cost = qty*(price+self.reserve)
            if (ticker in positions or not qty or cost > min(a['room'],a['cash'],a['daily_room'])
                    or self.db.execute("""SELECT 1 FROM submissions s JOIN proposals p ON p.id=s.proposal_id
                    WHERE json_extract(p.v,'$.ticker')=?""",(ticker,)).fetchone()):
                continue
            if fees_supported(self.api,series):
                return self.submit(ticker,side,'buy',qty,price,series,target=signal['target'],
                                   signal=signal,samples=n,wins=wins)
        return []
