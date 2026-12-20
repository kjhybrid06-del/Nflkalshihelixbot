# HELIX 619

Based on kjhybrid06-del/Nflkalshihelixbot main 563c5a4f1ad4a03da6628dce8b9dfd36b12cbfdd.
**Live auto-start is enabled when LIVE_TRADING_ENABLED=true. Deployment can place real orders without a Telegram activation command.**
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

## Deploy and operate

1. Extract this ZIP once. Keep both .gz data files compressed. Commit the extracted
   files at the root of the existing GitHub main branch. Keep secrets and the
   existing SQLite volume out of Git. Verify the linked Railway service deploys that
   commit with `python bot.py`. Avoid overlapping workers using the same account.
2. Keep the existing variables. A missing or false `LIVE_TRADING_ENABLED` selects
   learning only. With `true`, the first deployment of this version automatically
   arms the autonomous worker unless blocked by an unresolved submission or a stored
   stop or mode preference. Older releases did not persist explicit stops separately
   from ordinary restart pauses. Check the live flag before upgrading.
3. Check the startup message and send the following commands individually.

```
/status
/auto
/risk
/balance
/intel BTC
/intel ETH
/positions
/orders
```

An active worker reports ARMED and auto=on. This indicates mode only. Verify
authenticated reads and scan status separately. No routine activation is required.
Send `/stop` to halt orders, including exits. It persists through restarts and leaves
open holdings in place. `/auto off` stops autonomous entries and exits only.
`/auto learn` selects read-only scanning while leaving separate manual permissions
unchanged. The background history refresh continues. Telegram outages delay commands
and suspend scans. Monitor holdings directly with Kalshi during interruptions.

To resume after an explicit stop, confirm live is enabled. First review `/watches`
because explicit arming enables existing standing instructions. Then send separately

```
/arm
/auto on
/status
```

Automatic startup leaves standing watches disabled until an explicit /arm.
If a submission is uncertain, inspect Kalshi and use /reconcile. Unknown orders
block trading. Never resubmit blindly. Check partial fills and outside account activity.

## Market analysis

Use /intel BTC and /intel ETH for polling-based Coinbase USD spot, completed-minute
momentum, volume, standard deviation of 30 one-minute log returns, Wilder RSI14,
MACD 12/26 with 9-period signal, SMA5/20, Kalshi contract volume, strike, close time,
expected expiry and visible order book. Settlement timing can differ from expiry.
Kalshi uses a CF Benchmarks 60-second average. Coinbase is an imperfect proxy.
No exchange price feed replaces the official Kalshi settlement label.

The forecast combines 85% smoothed empirical frequency with 15% directional probability
from a normal log-return model. The latter uses distance to target, time, volatility
and bounded drift from momentum, moving averages, RSI, MACD and relative volume.
These fixed weights are heuristic. Historical group counts continue to update.
The original 95% Wilson lower bound must be at least 85% on 100+ settlements and
exceed price plus two cents. The blended estimate must also reach 85%. Ranking uses
the lesser probability after scheduled taker fees and estimated slippage of at least
one cent per contract or half the spread, whichever is larger. Expected net profit
assumes settlement. It cannot predict the actual exit. Both quotes and signals are
checked again before entry. Missing spot history, stale ticks, changed quotes,
unsupported contracts and insufficient displayed size block new autonomous buys.

The /auto report includes recent estimates and available risk room. Each scan
checks existing bot positions for profit-taking before buying. Reinvestment uses
updated available account cash after proceeds clear, with the same fixed $2 cap.
There is no automatic increase in stake or transfer of funds.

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
window, run `python refresh.py` followed by `python download_inputs.py`. That command replaces the bundled snapshot only
after validation. No Kalshi credentials are needed. Live worker cache refreshes are
separate from the bundled reproducibility file.

All replays start empty with a hypothetical $100 bankroll. They process completed
one-minute quotes in chronological order and release labels only after the recorded
settlement timestamp. Delayed settlements cannot enter earlier forecasts. The first
whole-cent ask 2–5 minutes before close is used per side. Sub-cent and unavailable
quotes are skipped. The gate uses the same two-cent per-contract fee allowance as
the worker. Simulated costs use the standard quadratic taker fee rounded upward per
order, in cents equal to ceil(7 × quantity × price_cents × (100 − price_cents) / 10000).
These are calculated costs. Actual private fees or fill receipts are unavailable.

One baseline holds to settlement. Both profit-taking variants check later completed minute bids for the
existing profit target. All assume a full fill at the displayed price and serialize
positions to avoid using uncertain concurrent marks. They cannot reconstruct order
depth, latency, queue position, slippage or partial fills. The Brier scores compare
the prior empirical group win rate with the quoted ask as a probability on groups
with at least 100 earlier results. Lower is better. One-contract quote and fee sums
describe Wilson-qualified observations before the price check. They are excluded from
trade P&L. A run with no trades gives no evidence of execution quality or profitability.

## Strategy and limits

The configurable HELIX_AUTO_SERIES default is KXBTC15M,KXETH15M.
These are crypto contracts. NFL Next Gen, sports scoreboards and /forecast remain
research tools. There is no validated sports model. Autonomous analysis supports only the two default series.
The worker samples up to 100 open markets per series per scan, roughly every 30 seconds
plus polling and network time. It records the first eligible whole-cent ask per event
and side 2–5 minutes before close. It later fetches finalized YES/NO results.
Each series, side and five-cent ask bucket needs 100 settled observations. The seed
can satisfy that minimum. Only new live observations compete for entry.
The 95% Wilson lower bound remains an independent entry requirement.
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
Only standard quadratic series with multiplier one qualify. Entries are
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


## Advanced walk-forward comparison

The additional spot90.json.gz file contains 129,705 one-minute close and volume
pairs per asset and 17,072 Kalshi floor strikes. Each spot key is the minute end.
The replay uses 90 contiguous bars ending at or before the quote. It uses the
last completed close instead of the live ticker. Strike metadata is assumed fixed at
open. Original publication delays and historical order book sizes are unavailable.
The advanced run uses recorded spreads and assumes adequate depth. Because the
original gate excluded every entry, additional depth checks could only exclude
more. The replay cannot verify realized fees, live slippage or exit performance.

| Measure | Original profit-taking | Advanced |
|---|---:|---:|
| Observations with sufficient prior results | 17,052 | 17,052 |
| Qualifying trades | 0 | 0 |
| Win rate | Undefined | Undefined |
| Net profit | $0 | $0 |
| Trading fees | $0 | $0 |
| Maximum realized drawdown | $0 | $0 |
| BTC Brier, lower is better | 0.166857 | 0.166777 |
| ETH Brier, lower is better | 0.159926 | 0.159961 |

The BTC score improved slightly and the ETH score worsened slightly. Neither beat
the raw ask baseline. These are chronological out-of-sample observations within
an already studied dataset. No profitable edge has been demonstrated.
