# HELIX 619 | Multi-market worker

Built from GitHub main b220fcc780b7adf377586e8a6ceba3f36940d270.
No live order was placed in testing. **No group ships approved for autonomous orders.**
Public-data simulation runs without trading. A live-enabled deployment can submit real
orders later, automatically, when a specific group passes its validation checks.
A qualifying group is evidence from that group only. There is no guaranteed trading cadence.

## Railway deployment

1. Back up the existing persistent volume. Keep one worker, one account and the existing
   GitHub repository and Railway connection. Avoid overlapping deployments. Keep the
   existing SQLite database and secrets on Railway. Never upload them to GitHub.
2. Extract the outer ZIP once and place the files in the repository root. Keep both
   .gz files compressed and include online-seed.json. Commit to the connected branch.
   The Procfile, railway.json, requirements.txt and start command `python bot.py` are unchanged.
3. Preserve the existing KALSHI_BASE_URL, KALSHI_API_KEY_ID, KALSHI_PRIVATE_KEY,
   TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, HELIX_DB_PATH, POLL_SECONDS,
   FEE_RESERVE_CENTS_PER_CONTRACT and LIVE_TRADING_ENABLED settings. Use a private chat.
   The default database needs the existing /data mount. New model records go to
   helix-models.sqlite3 alongside the existing database. Preserve that file and its WAL
   on upgrades. Loss of model state discards validation and restarts the review clock.
4. Check Railway for HELIX discovery logs and Telegram for startup and /status.
   With live disabled or absent the worker learns only. With live enabled, no
   startup command is required unless a persistent stop, mode preference or unresolved
   submission is present. Authenticated requests, Railway persistence, Telegram delivery,
   live fills and real fees were not verified in this build.

The commands below are optional for normal collection.

| Command | Use |
|---|---|
| /universe | Last scan by category, review time, rejection counts and top research estimates |
| /paper | Warm observations, current simulation outcomes, Brier score and hypothetical net |
| /review | Forward validation totals and last completed 14-day assessment |
| /status and /auto | Trading mode, risk and scanner status |
| /intel BTC and /intel ETH | Spot and contract comparison |
| /risk, /balance, /orders, /positions | Authenticated account checks |
| /research, /collectors, /ngsstatus, /ngs FULL NAME | Existing research and NFL cache |
| /diagnostics | Recent sanitized execution and legacy scanner diagnostics |
| /stop | Persistently stop bot orders including exits. Existing positions remain open. |
| /auto learn or /auto off | Suspend autonomous orders. Manual permissions are separate. |

Public observation and simulation continue during a stop. Telegram polling outages
suspend order scans. Monitor existing positions directly during an outage. After
an explicit stop, review /orders and /watches, then send /arm followed by /auto on
and /status to resume. Explicit /arm also activates legacy standing watches. Resolve
ambiguous submissions against Kalshi and /reconcile before resuming. Legacy manual
approvals and user-defined watches are distinct from model selection.

## Discovery and current coverage

The worker refreshes the public series catalog every six hours. Six background
workers rotate through category priorities, the catalog and paginated open events.
One page of up to 100 open markets per selected series is fetched per turn, with
cursors retained in memory. The target interval is 30 seconds plus delays for
requests, retries and settlement backlog. BTC and ETH 15-minute series are
prioritized, not exclusive. HELIX_AUTO_SERIES remains a legacy crypto status setting.
This is sampled coverage. It cannot guarantee detection of every short-lived market.
Only the main worker can place orders. It ranks by estimated net cents and
attempts at most one autonomous order per scan, with exits first.

| Area | Research and validation scope | Current live entry status |
|---|---|---|
| BTC and ETH 15-minute | 90-day history, Coinbase proxy, technical indicators and CF Benchmarks contract checks | No positive qualified historical entry |
| Additional crypto | Catalog and book estimates, SOL 15-minute rule mapping and optional financial proxy | Awaiting evidence or unsupported terms |
| NFL props | Passing, rushing, receiving, receptions and passing touchdowns. Exact-name Next Gen weekly data when available | Awaiting verified schedules and evidence |
| NBA props | Points, assists and rebounds. ESPN pregame leaders when matched | Awaiting evidence, partial player coverage |
| College and other sports | Selected college football and basketball, NFL, NBA, WNBA, MLB and NHL game winners. ESPN event matching | Awaiting evidence. Unmatched game starts blocked |
| Stock prices | Search financial, business and company series for share-price terms. Existing stock indicators remain active | No matching series identified. No order adapter |
| Indexes | Selected S&P 500 and Nasdaq 100 thresholds. Cached indicators and series-specific calibration | Awaiting evidence |
| Commodities | Selected gold and WTI thresholds, daily financial proxies | Awaiting evidence |
| Weather | Selected city highs with Open-Meteo as a proxy. NYC high has a settlement rule mapping | Awaiting evidence or unsupported terms |
| Politics, elections and remaining catalog | Two-sided quote estimates and independent paper observations where supported | Research only. No audited order adapter |

Missing features can produce a separate book-based research estimate. A midpoint
estimate by itself confers no trading authorization. Sports times use one unique
pregame ESPN match within eight hours of the Kalshi occurrence time. The generic
schedule uses 15–120 minutes before game start for NFL/college/other sports and
15–90 for NBA props. Close-relative ranges are 2–5 minutes for crypto, 10–60 for
indexes, 15–90 for commodities, 1–6 hours for weather and 15–60 minutes for stock
research. Politics and elections use a 6–24 hour research band. The latter categories
remain blocked regardless of forecast accuracy. Nonbinary settlements, uncertain
schedules, unrecognized terms, missing prices, insufficient depth, fractional-cent
entries and unsupported fees cannot authorize autonomous buys.

## What learns continuously

The paper simulator starts with 25,049 prequential side forecasts from 17,072
historical BTC/ETH contracts. Its initial state is loaded once. It compares a
series-specific base estimate, the market midpoint and a recent-frequency expert.
The base uses the existing technical crypto model or calibrated group history with
market and optional research features. After 20 labels, 35% of the estimate comes
from the error-weighted expert mixture. Squared error and recent frequency update
after each confirmed binary settlement. This can improve or worsen forecasts.
In-window and general research states are separate. Live evaluations can repeat
on fresh quotes. The first observation per group and event stays fixed.

The /paper net is a sum of independent positive-estimate what-if scenarios, including
blocked research quotes. It assumes fills at observed asks through settlement, charges
estimated taker fees and slippage, and does not simulate a single funded portfolio.
It is not cash, a trade count or a substitute for the eligibility tests. The worker
stores labels only after public settlement time. Late results do not retroactively
change an assessment. Only original forward observations count toward live approval.

## Live qualification and the fortnightly review

Each group separates series, strike type, model input variant, side, five-cent
price band, settlement sources, fee schedule, terms URL, window and reserve.
Recognized rules and exact contract terms are checked again before submission.
The default minimum is 85% for both forecast and 95% Wilson lower bound, with
100 or more prior settled observations in the group. An additional prospective
test needs at least 100 settled qualifying events, Wilson at least 85%, positive
net results after costs and a lower Brier score than the midpoint.

Every 14 days from the first model database initialization, each group is assessed
separately on its preceding non-overlapping 14 days. In the additional 75% to
below-85% confidence band, at least 100 distinct settled events must clear the
remaining checks. Each week must have at least 25 confirmed events and positive net
results. The full window must have a 95% Wilson lower bound of at least 75% and
beat the midpoint on Brier score. Missing and void outcomes at cutoff are charged
as losses for this assessment. Only the passing group's additional band is enabled
for the next period. Failure or missing evidence restores 85%. Forecasts at or
above 85% retain their own forward validation requirement. Changing thresholds
does not change stakes. The startup seed and historical replay cannot activate 75%.

The conservative price gate requires the Wilson lower bound to exceed ask plus
two cents. The lower of probability and Wilson must also imply a positive net after
fees and estimated slippage. For supported standard quadratic taker orders, fee
cents are ceil(7 × multiplier × quantity × price_cents × (100 − price_cents) / 10000).
Live execution additionally requires the existing multiplier-one fee check. The
20-cent minimum reserve per contract is for sizing and risk. Slippage is estimated
at half the spread or one cent per contract, whichever is larger. Fees and depth are
rechecked against live metadata and order books. Neither fills nor costs are certain.

The $2 stake includes the reserve. All categories use the same account-wide 25%
exposure limit, current cash, existing holdings, resting-order block and $5 UTC daily
loss entry cutoff. Daily equity is anchored on first observation, adjusted for applied
transfers. This does not guarantee a maximum realized loss. No stake escalation.
Reinvestment draws on the next available account balance. Existing journal,
ticker deduplication, fill-or-kill buys and reduce-only profit exits remain in use.
An exit requires an estimated cent of net gain after basis, reported fees and the
exit allowance. Account changes outside the bot, delays and partial fills require supervision.

## Reproduce and interpret the results

Install with `python -m pip install -r requirements.txt` and run
`python -m unittest discover`. The integration tests use isolated SQLite files,
synthetic settlements and simulated order transports. Run these offline checks
from the project root with the shipped files.

- `python backtest.py` reproduces backtest-results.json for the prior crypto strategy.
- `python review_replay.py` reproduces review-results.json for six historical windows.
- `python sensitivity619.py` reproduces sensitivity-results.json. It changes no policies.
- `python online619.py` regenerates online-seed.json. It cannot reset an existing live ledger.

The crypto replay uses recorded whole-cent minute quotes and settlement timestamps,
plus Coinbase minute closes as a proxy. It does not contain the full historical book.
The original and advanced replays each had zero trades, undefined win rate, $0
trading fees, $0 net and $0 realized drawdown. Of 2,908 additional 75–85% side
observations, zero cleared costs and price. The threshold sensitivity analysis
varies the confidence screen only and counts pre-validation candidates. It does not
represent real fills. The adaptive replay scored 17,052 eligible forecasts and
produced no entry at 85%. Brier scores were 0.16345 prior, 0.16325 adaptive and
0.16261 midpoint. Lower is better. No profitable edge is established.

Public scan summaries in public-scan-results.json come from isolated, read-only
checks with ESPN scoreboard fixtures retrieved for the current schedule. They are
snapshots, not exhaustive validation. The source contexts use Kalshi public APIs,
Coinbase Exchange, ESPN, nflverse Next Gen Stats, Yahoo Finance and
[Open-Meteo](https://open-meteo.com/) weather data. Check data-provider use
terms for your deployment. Contracts always settle according to Kalshi rules.
