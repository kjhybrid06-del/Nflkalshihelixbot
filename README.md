# HELIX 619

Based on kjhybrid06-del/Nflkalshihelixbot main efbc58400c66c6682254a269a586ecc2b0164004.
This package starts paused. It contains code capable of sending real orders.
No deployment, authenticated Kalshi requests, real orders or Telegram messages were performed during verification.

## Running the worker

Keep the existing Railway service, GitHub branch linkage, Procfile, railway.json,
requirements.txt and environment secrets. Apply the source tree at repository root.
Use one worker with its persistent volume mounted at /data. Preserve the existing
SQLite file and back it up before upgrading. The new samples table is additive.
The start command remains `python bot.py`. No new secrets are needed.
Keep KALSHI_BASE_URL, KALSHI_API_KEY_ID, KALSHI_PRIVATE_KEY, TELEGRAM_BOT_TOKEN,
TELEGRAM_CHAT_ID, HELIX_DB_PATH, POLL_SECONDS and FEE_RESERVE_CENTS_PER_CONTRACT
as configured. Use a private Telegram chat since the bot trusts the configured chat ID.

1. Check /status and /watches. Send /auto learn to collect observations without
   enabling autonomous orders. Leave manual trading paused for observation only.
2. Check /auto for settled side counts and scan diagnostics. /collectors reports
   separate research feeds. /balance and /risk require authenticated Kalshi access.
3. For real orders, LIVE_TRADING_ENABLED must be true and the account must pass
   /arm checks. /arm also activates existing standing watches. Review them first.
   /auto on then grants ongoing authority for both autonomous entries and exits.
4. /auto off stops autonomous entries and exits. /stop disarms all order paths.
   Neither liquidates positions. Restarting requires rearming and reselecting a mode.
   Telegram polling failures suspend scans. Review /orders and /positions directly
   against Kalshi after failures. /reconcile only clears submissions it can locate.
   Manually supervise ambiguous fills, fractional balances and externally altered positions.

## Strategy and limits

The configurable HELIX_AUTO_SERIES default is KXBTC15M,KXETH15M.
These are crypto contracts. NFL Next Gen, sports scoreboards and /forecast remain
research tools. There is no validated sports model. Use comparable binary series only.
The worker samples up to 100 open markets per series per scan, roughly every 30 seconds
plus polling and network time. It records the first eligible whole-cent ask per event
and side 2–5 minutes before close. It later fetches finalized YES/NO results.
Each series, side and five-cent ask bucket needs 100 settled observations. A fresh
database cannot immediately trade. Only new observations compete for entry.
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
