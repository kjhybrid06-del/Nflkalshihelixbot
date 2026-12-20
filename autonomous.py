"""Forward calibration from Kalshi quotes and subsequent binary settlements."""
import datetime as dt
import os
import re
import time
from decimal import Decimal as D

from diagnostics619 import Diagnostics, Rejection, stage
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
        self.universe = None
        self.h = helix
        self.api = helix.api
        self.db = helix.store.con
        self.quote = quote
        self.reserve = reserve
        self.mode = 'off'
        self.summary = 'No scan yet'
        self.monitor = 'No position scan yet'
        self.latest = {}
        self.diag = Diagnostics()
        self.attempts = self.scored = 0
        self.progress = 'No snapshot loaded'
        self.db.execute("""CREATE TABLE IF NOT EXISTS samples(
            event TEXT, side TEXT, ticker TEXT, series TEXT, bucket INTEGER,
            due REAL, win INTEGER, PRIMARY KEY(event,side))""")
        self.db.execute('CREATE INDEX IF NOT EXISTS calibration ON samples(series,side,bucket,win)')
        self.db.execute('CREATE INDEX IF NOT EXISTS samples_ticker ON samples(ticker)')
        self.db.execute('CREATE INDEX IF NOT EXISTS pending_samples ON samples(win,due)')

    def status(self):
        from prediction import lower
        lines = [f'Auto {self.mode} | 85% Wilson default, 75% only after a passing 14-day review | 100 settlements/group | $2 cap',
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
        if self.universe is not None:
            lines.append(self.universe.report)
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

    def note(self,series,side,ticker,stage_name,reason=None,**data):
        self.latest[series,side] = self.diag.record(stage_name,reason,ticker,side,**data)

    def remember_first_quote(self,event,side,ticker,series,bucket):
        """Record one learning observation. This is independent of scoring and orders."""
        cursor = self.db.execute(
            'INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,NULL)',
            (event,side,ticker,series,bucket,time.time()+360))
        return cursor.rowcount

    def candidates(self):
        with stage('settlement'):
            self.settle()
        for series in SERIES:
            with stage('market_list'):
                markets = self.api.call('GET', 'markets', params={
                    'series_ticker':series, 'status':'open', 'limit':100})['markets']
            if not markets:
                self.note(series,'',series,'market_list','no_open_market')
            for m in markets:
                ticker = m.get('ticker','') if isinstance(m,dict) else ''
                try:
                    if not eligible(m, series):
                        if not m.get('rules_primary'):
                            raise Rejection('missing_rules')
                        seconds=history.timestamp(m['close_time'])-time.time()
                        reason='outside_entry_window' if not 120<=seconds<=300 else 'inactive_or_ticker_mismatch'
                        self.note(series,'',ticker,'eligibility',reason,seconds_left=seconds)
                        continue
                except (TypeError,AttributeError,KeyError,ValueError) as exc:
                    self.note(series,'',ticker,'eligibility',exc=exc,alert=True)
                    continue
                event = m['event_ticker']
                for side in ('yes','no'):
                    try:
                        price = self.quote(m, side, 'buy')
                    except ValueError as exc:
                        self.note(series,side,ticker,'quote',exc=exc)
                        continue
                    bucket = price // 5
                    added = self.remember_first_quote(event,side,ticker,series,bucket)
                    # Use the current bucket on every scan. The retained first quote
                    # is pending until settlement and must never supply its own label.
                    if not added:
                        original = self.db.execute(
                            'SELECT ticker,win FROM samples WHERE event=? AND side=?',
                            (event,side)).fetchone()
                        if original != (ticker,None):
                            self.note(series,side,ticker,'observation','settled_or_conflicting_event')
                            continue
                    wins,n = self.db.execute("""SELECT coalesce(sum(win),0),count(win)
                        FROM samples WHERE series=? AND side=? AND bucket=?""",
                        (series,side,bucket)).fetchone()
                    qty = 200//(price+self.reserve)
                    facts=dict(quote_c=price,qty=qty,n=n,wins=wins,reserve_each_c=self.reserve,
                               sample_added=added,bucket=bucket)
                    if not qty or n<100:
                        self.note(series,side,ticker,'precheck','stake_too_small' if not qty else 'sample_below_100',**facts)
                        continue
                    self.attempts+=1
                    try:
                        signal = signals.evaluate(self.api,m,series,side,price,wins,n,qty)
                    except (KeyError,IndexError,ValueError,TypeError,ArithmeticError,RuntimeError,requests.RequestException) as exc:
                        expected=getattr(exc,'code','') in ('outside_entry_window','book_ask_changed','insufficient_depth')
                        self.note(series,side,ticker,'evaluate',exc=exc,alert=not expected,**facts)
                        continue
                    self.scored+=1
                    self.note(series,side,ticker,'advanced',signal['reason'],**facts,
                              probability=signal['probability'],wilson=signal['bound'],
                              net_c=signal['net'],conservative_c=signal['conservative'],
                              fee_c=signal['fees'],slip_c=signal['slippage'],spread_c=signal['depth']['spread'])
                    if signal['allowed']:
                        yield (signal['conservative'],ticker,side,price,series,signal,n,wins)

    def validate_entry(self,p,m):
        if self.universe is None:
            raise Rejection('validation_service_unavailable')
        self.universe.check(self.api,p,m)

    def opportunities(self):
        if self.universe is None:
            # Standalone diagnostics can score but have no automatic order authority.
            list(self.candidates())
            return []
        rows,_,cutoff,expiry=self.universe.current
        self.attempts=self.scored=len(rows)
        if not 0<=time.time()-cutoff<60:
            self.summary='Waiting for current public data'
            return []
        self.settle()
        for r in rows:
            if r['series'] in signals.SYMBOLS and r['learn']:
                self.remember_first_quote(r['event'],r['side'],r['ticker'],r['series'],int(r['price']//5))
        return list(self.universe.candidates())

    def recheck(self,p,m):
        if p.get('target')!=float(m['floor_strike']):
            raise Rejection('target_changed')
        wins,n=self.db.execute("""SELECT coalesce(sum(win),0),count(win) FROM samples
            WHERE series=? AND side=? AND bucket=?""",
            (p['auto_series'],p['outcome'],p['price']//5)).fetchone()
        check=signals.evaluate(self.api,m,p['auto_series'],p['outcome'],p['price'],wins,n,p['qty'])
        if not check['allowed']:
            raise Rejection('recheck_'+check['reason'])
        age = time.time()-p['created']
        if not 0<=age<=30:
            raise Rejection('stale_entry',age_s=age)

    def submit(self, ticker, side, action, qty, price, series, **details):
        import uuid
        pid = uuid.uuid4().hex
        self.h.store.new(pid, dict(ticker=ticker, outcome=side, action=action,
            qty=qty, price=price, max_cents=200, created=time.time(),
            cid=str(uuid.uuid4()), auto_series=series, **details))
        try:
            return [f'AUTO {action} {ticker} {side} x{qty} at {price}¢ limit\n' + self.h.approve(pid)]
        except Exception as exc:
            self.note(series,side,ticker,'submit_'+action,exc=exc,alert=True)
            raise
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
            except ValueError as exc:
                self.note(series,side,ticker,'exit_quote',exc=exc)
                continue
            if not self.profitable(row,bid):
                self.note(series,side,ticker,'exit','profit_target_not_met',bid_c=bid)
                continue
            if not fees_supported(self.api,series):
                self.note(series,side,ticker,'exit','unsupported_fee_schedule')
                continue
            return self.submit(ticker,side,'sell',abs(int(size)),bid,series)
        return []

    @staticmethod
    def profitable(row,bid):
        basis = D(row['market_exposure_dollars'])
        fees = D(row['fees_paid_dollars'])
        return basis > 0 and fees >= 0 and abs(position(row))*(bid-2) >= (basis+fees)*100+1

    def scan(self):
        self.latest.clear()
        self.attempts = self.scored = 0
        started = time.time()
        self.summary = 'Scan in progress'
        try:
            return self._scan()
        finally:
            stamp = dt.datetime.fromtimestamp(started,dt.timezone.utc).isoformat(timespec='seconds')
            self.summary = (f'{stamp} | advanced attempted={self.attempts}, scored={self.scored} | '
                            f'{self.summary} | {time.time()-started:.1f}s')

    def _scan(self):
        if self.mode == 'off':
            self.summary='Off'
            return []
        if self.mode == 'on':
            with stage('account'):
                self.h.ready()
                a = self.h.account()
                positions = {r['ticker']:r for r in self.api.positions() if position(r)}
            self.monitor = f"Positions {len(positions)} | cash ${a['cash']/100:.2f} | available entry budget ${min(a['cash'],a['room'],a['daily_room'])/100:.2f}"
            result = self.exit(positions)
            if result:
                self.summary='Exit processed'
                return result
        ranked = sorted(self.opportunities(),key=lambda item:item[0],reverse=True)
        self.summary = f'{len(ranked)} qualifying quotes'
        if self.mode != 'on' or not ranked:
            return []
        for _,ticker,side,price,series,signal,n,wins in ranked:
            qty = 200 // (price+self.reserve)
            cost = qty*(price+self.reserve)
            reason=None
            if ticker in positions:
                reason='existing_position'
            elif cost>a['daily_room']:
                reason='daily_limit'
            elif cost>a['room']:
                reason='exposure_limit'
            elif cost>a['cash']:
                reason='cash_limit'
            elif self.db.execute("""SELECT 1 FROM submissions s JOIN proposals p ON p.id=s.proposal_id
                    WHERE json_extract(p.v,'$.ticker')=?""",(ticker,)).fetchone():
                reason='prior_submission'
            elif not fees_supported(self.api,series):
                reason='unsupported_fee_schedule'
            if reason:
                self.note(series,side,ticker,'entry',reason)
            else:
                return self.submit(ticker,side,'buy',qty,price,series,target=signal['target'],
                                   signal=signal,samples=n,wins=wins)
        return []
