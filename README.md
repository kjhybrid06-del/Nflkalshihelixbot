# HELIX — Kalshi live-order trading build (December 19, 2026)

This is **real Kalshi production API code**, not a paper-trading simulator. Orders use the **current V2 `POST /portfolio/events/orders` endpoint**, with fill-or-kill limit orders, a unique client ID, a durable submission journal, Telegram approvals, and a conservative 25% bankroll rule. It has **not** been verified against the user's live Kalshi account. Do not claim it is live until a real order can be inspected on Kalshi.

## What is actually implemented

- RSA-PSS or Ed25519 API-key signing; `/balance`, `/positions`, `/orders`, market search.
- Live V2 **buy AND sell** contract orders through Telegram, with exact-ticker proposals and approval IDs; stops new orders on `/stop`.
- Default stake $2; `/stake` adjusts it; `/buy ... 50` permits proposing a larger $50 trade subject to available cash and 25% risk room.
- Rules-driven **automatic live orders** for user-authorized watches: `/watch EXACT_TICKER yes|no MAX_PRICE_CENTS [BUDGET]`. Each watch fires once if the quote is at or below the user-approved price; it cannot infer a winning bet or promise profit. `/watches` and `/unwatch ID`.
- Bankroll headroom conservatively counts open prepaid positions as potentially worthless; committed money is distinguished from realized losses. Verified finalized deposits/withdrawals adjust the equity baseline; pending transfers block trading. A 25% risk threshold is an attempted control, **not a guaranteed maximum loss**.
- No order retry after an ambiguous network response; `/reconcile` can find an order by its client ID. Unknown orders remain blocked if no matching Kalshi order is returned.
- Durable SQLite store for Telegram offsets, proposals, approvals, watch orders and order-write journal. One worker instance only.
- 42 local automated tests. These are mocks and pure-function tests, **not** a verified live end-to-end order.

## Not implemented (do not mistake for done)

- Verified third-party **live sports-statistics/injury/weather feeds**, calibrated NFL/NBA/etc probability models, natural-language game interpretation, and AI-recommended profitable bets. Market price alone is not a calibrated prediction.
- Intelligent third/fourth-quarter hold-vs-exit decisions, automatic early exits, or best-of-three big-bet optimization. Manual `/sell` is available but fills are not guaranteed.
- Exact fee estimation for every fee schedule/series: budget uses **at least 20 cents per contract as a conservative reserve**, not a binding actual fee quote. Review actual fees in Kalshi.
- External account and actual-order verification; no guarantees of reliable returns, execution, or the 25% loss boundary.

## Installation — replace the code, not your accounts

1. **GitHub**: open existing `kjhybrid06-del/NFLkalshihelixbot`. Use `Add file → Upload files` and upload the files extracted from this ZIP into the **repository root** (not inside an extra folder); commit to `main`. GitHub may show conflicts for existing filenames; overwrite only these known project files. You do **not** need to delete your repository or recreate Telegram/Kalshi accounts.
2. **Railway**: connect existing service to that repository, branch `main`. Use **one replica**. Start command `python bot.py`.
3. **Railway volume**: in the service add a **persistent volume mounted at `/data`**, required for crash-safe approval/order journaling. `HELIX_DB_PATH=/data/helix.sqlite3`. The bot rejects live startup when the expected `/data` mount is missing.
4. **Railway Variables** (secrets must never go into GitHub or this chat):

   | Variable | What to paste |
   |---|---|
   | `KALSHI_API_KEY_ID` | API Key ID of the Kalshi key selected for HELIX |
   | `KALSHI_PRIVATE_KEY` | Entire corresponding Kalshi **private** PEM key text, including BEGIN/END lines; use actual newlines or `\\n` |
   | `TELEGRAM_BOT_TOKEN` | Your existing Telegram BotFather bot token |
   | `TELEGRAM_CHAT_ID` | Your Telegram numeric chat ID |
   | `LIVE_TRADING_ENABLED` | `true` to authorize the *possibility* of production orders; bot still starts paused |
   | `HELIX_DB_PATH` | `/data/helix.sqlite3` |

   **Important:** The Kalshi Key ID and private key MUST belong to the same newly generated keypair. A masked value in Railway does not prove it matches. Avoid exposing secrets in screenshots or commits. Rotate compromised Telegram bot tokens.
5. Deploy. Confirm `/status` and `/balance` respond accurately against your Kalshi account, including deposits/withdrawals, before `/arm`.
6. After reviewing live prices and account positions, Telegram `/arm` allows **real orders**. `/stop` pauses new orders immediately, but does not unwind positions or cancel third-party orders. Commands to copy:

   ```text
   /status
   /balance
   /markets raiders
   /stake 2
   /buy EXACT_MARKET_TICKER yes 2
   /approve PROPOSAL_ID
   /orders
   /positions
   /stop
   ```

   **Optional** standing rule-based live order (no AI probability judgment):

   ```text
   /watch EXACT_MARKET_TICKER yes 40 2
   /watches
   /unwatch WATCH_ID
   ```

   Example `/watch ... yes 40 2` means make **one** live YES purchase on the exact contract when ask is 40¢ or less and the $2 budget/risk rule allows it. `/arm` must be active. The bot never invents market tickers or sports predictions.

7. If Kalshi returns an error, read Railway deployment logs but **never print or send private keys**. Check keypair match, API key permissions, V2 API availability and Railway persistent volume before touching source code. Check Kalshi directly for accepted or partially filled orders. Use `/reconcile` if a submission was ambiguous; never repeat an order without verifying the account.

## Current official API references

- https://docs.kalshi.com/api-reference/orders/create-order-v2
- https://docs.kalshi.com/getting_started/quick_start_authenticated_requests
- https://docs.kalshi.com/api-reference/portfolio/get-balance
- https://docs.kalshi.com/api-reference/orders/get-orders
- https://docs.kalshi.com/getting_started/fee_rounding

## Validation

Run locally: `python -m unittest -v test_bot.py`. Automated tests use mocked market/account data and **never** submit real orders. `LIVE_TRADING_ENABLED` defaults to false until configured, and the process always starts disarmed after a restart.
