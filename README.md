# HELIX 619

Based on kjhybrid06-del/Nflkalshihelixbot main 3d944e291e7a61f33bb828dfae2e423d2097b482.
This package starts paused. It contains code capable of sending real orders.
No deployment, authenticated Kalshi requests, real orders or Telegram messages were performed during verification.

## Running the worker

Keep the existing Railway service, GitHub branch linkage, Procfile, railway.json,
requirements.txt and environment secrets. Apply the source tree at repository root.
Use one worker with its persistent volume mounted at /data. Preserve the existing
SQLite file and back it up before upgrading. The existing samples table and event/side key are reused.
The start command remains `python bot.py`. No new secrets are needed.
Keep KALSHI_BASE_URL, KALSHI_API_KEY_ID, KALSHI_PRIVATE_KEY, TELEGRAM_BOT_TOKEN,
TELEGRAM_CHAT_ID, HELIX_DB_PATH, POLL_SECONDS and FEE_RESERVE_CENTS_PER_CONTRACT
as configured. Use a private Telegram chat since the bot trusts the configured chat ID.

1. Check /status and /watches. The worker starts in /auto learn mode with
   orders paused. Leave manual trading paused for observation only.
2. Check /auto for settled side counts and scan diagnostics. /collectors reports
   separate research feeds. /balance and /risk require authenticated Kalshi access.
3. For real orders, LIVE_TRADING_ENABLED must be true and the account must pass
   /arm checks. /arm also activates existing standing watches. Review them first.
   /auto on then grants ongoing authority for both autonomous entries and exits.
4. /auto off stops autonomous entries and exits. /stop disarms all order paths.
   Neither liquidates positions. Restarts return to passive learning.
   Telegram polling failures suspend scans. Review /orders and /positions directly
   against Kalshi after failures. /reconcile only clears submissions it can locate.
   Manually supervise ambiguous fills, fractional balances and externally altered positions.

## Historical learning

Keep `kalshi90.jsonl.gz` intact at the repository root alongside bot.py. On startup
HELIX reads the bundled file or a newer valid cache beside HELIX_DB_PATH. No database
replacement or migration command is needed. A background task refreshes the rolling
90-day snapshot every six hours and retries failed updates after 30 minutes. It uses
public GET requests only. This catch-up continues while orders are paused, including
after /stop. Live quote polling resumes with /auto learn. Older observations already
in SQLite are retained. The 90-day window applies to imports.

The /auto response shows refresh progress or snapshot time, contracts in the current
window, eligible sides and newly inserted rows. For each asset it shows pending and
settled side counts and groups passing each threshold. Each YES or NO line contains
20 counts, left to right from 0–4¢ through 95–99¢. The two outcomes are correlated.
Each group receives at most one observation per event. A group crossing 100 still
needs the Wilson and price checks before any order.

The read-only importer queries Kalshi /markets with settled status and /historical/markets
with pagination, deduplicates tickers and uses /markets/candlesticks plus the historical
single-market endpoint. It verifies the series schedule and checks /series/fee_changes.
Unrecognized fee changes stop refresh for review. The snapshot header gives the UTC
cutoff as Unix seconds. Each following line stores event, ticker, close timestamp,
settlement timestamp, final outcome and a list of minute-end timestamps with YES ask
and bid in ten-thousandths of a dollar. NO ask is one dollar minus YES bid.
Original live price buckets take precedence over historical replacements.

## Reproducing the backtests

Run `python backtest.py` offline to reproduce `backtest-results.json`. To obtain a new
window, run `python refresh.py` first. That command replaces the bundled snapshot only
after validation. No Kalshi credentials are needed. Live worker cache refreshes are
separate from the bundled reproducibility file.

Both replays start empty with a hypothetical $100 bankroll. They process completed
one-minute quotes in chronological order and release labels only after the recorded
settlement timestamp. Delayed settlements cannot enter earlier forecasts. The first
whole-cent ask 2–5 minutes before close is used per side. Sub-cent and unavailable
quotes are skipped. The gate uses the same two-cent per-contract fee allowance as
the worker. Simulated costs use the standard quadratic taker fee rounded upward per
order, in cents equal to ceil(7 × quantity × price_cents × (100 − price_cents) / 10000).
These are calculated costs. Actual private fees or fill receipts are unavailable.

One run holds to settlement. The other checks later completed minute bids for the
existing profit target. Both assume a full fill at the displayed price and serialize
positions to avoid using uncertain concurrent marks. They cannot reconstruct order
depth, latency, queue position, slippage or partial fills. The Brier scores compare
the prior empirical group win rate with the quoted ask as a probability on groups
with at least 100 earlier results. Lower is better. One-contract quote and fee sums
describe Wilson-qualified observations before the price check. They are excluded from
trade P&L. A run with no trades gives no evidence of execution quality or profitability.

## Strategy and limits

The configurable HELIX_AUTO_SERIES default is KXBTC15M,KXETH15M.
These are crypto contracts. NFL Next Gen, sports scoreboards and /forecast remain
research tools. There is no validated sports model. Use comparable binary series only.
The worker samples up to 100 open markets per series per scan, roughly every 30 seconds
plus polling and network time. It records the first eligible whole-cent ask per event
and side 2–5 minutes before close. It later fetches finalized YES/NO results.
Each series, side and five-cent ask bucket needs 100 settled observations. The seed
can satisfy that minimum. Only new live observations compete for entry.
The scanner ranks by the 95% Wilson lower bound minus ask and a two-cent fee estimate.
The bound must reach 85% and expected net value must be positive. This empirical
estimate has no independent performance validation. Correlated outcomes, selection
effects, stale quotes and regime changes can invalidate it. No return is guaranteed.

One autonomous submission per ticker, at most one per scan. The $2 buy budget includes
the existing reserve of at least 20 cents per contract. Whole contracts may spend less.
Manual /stake, approvals and watches retain separate sizing and do not use the model.
New buys share a 25% current equity limit accounting for marked holdings and cost
basis, plus the original daily headroom check. A $5 observed equity loss locks buys
for the UTC day. The baseline is the first account reading of that day, adjusted
for applied transfers. Open marked value reduces available daily budget. This cannot
guarantee a maximum realized loss, especially with outages or outside activity.

Automatic exits target at least one cent estimated net gain for the full remaining
bot position after reported basis, fees paid and two cents per contract for sale.
Only standard quadratic series with multiplier up to one qualify. Entries are
fill-or-kill. Exits are reduce-only immediate-or-cancel and can partially fill.
Fees, liquidity and changing prices can prevent profits. Avoid concurrent trading
in the same account. The bot cannot identify individual lots after outside trades.

## Verification

Install with `python -m pip install -r requirements.txt`. Run `python -m unittest discover -v`.
Tests use fixtures, temporary SQLite storage and a simulated signed HTTP exchange.
Public read-only Kalshi market and fee lookups succeeded for both default series.
Live settlement collection through a complete cycle, credentials, fills, real fees,
Railway persistence, Telegram delivery and strategy profitability remain unverified.
See REQUIREMENTS_SCOPE.md for the original research backlog.

## Bundled 90-day run

The window ended 2026-12-20 02:33:10 UTC. Kalshi returned 8,536 BTC and 8,536 ETH
settlements. All 17,072 contracts have five pre-close minute rows. Of those contracts,
13,761 offered at least one eligible entry quote. The other 3,311 remain in the file
for audit. There were 25,049 eligible side observations. Of these, 17,052 had 100
prior settlements in their group and 1,034 also cleared the 85% Wilson requirement.
Zero passed the final price and fee check. Both runs had zero simulated trades.
The empirical probability estimates had slightly higher (worse) Brier scores than
the ask-price baseline on both assets. Faster startup does not establish an edge.
