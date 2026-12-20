# HELIX 619 | One real buy only

This is a live execution test. Uploading this build does not send an order.
A private Telegram confirmation can spend real money. Plan for a total loss of
the amount spent. The strategy has no demonstrated profitable edge.

## Installation

1. Stop the old worker's trading with /stop and check existing orders and positions
   directly in Kalshi. This test worker will not manage existing positions.
2. Extract this ZIP once. Upload the files together at the root of the existing
   repository. Leave the two inner .gz files compressed. Keep Railway variables,
   GitHub connection and persistent database. Use a single Railway worker with
   python bot.py and the mounted persistent /data volume. Do not run an old
   trading process alongside it. Do not upload credentials or delete the database.
3. Keep the existing Kalshi production credentials and private Telegram chat.
   LIVE_TRADING_ENABLED must be true for a real order. Verify the NEW worker
   reports ONE LIVE BUY ONLY in response to /teststatus before proceeding.
   /arm, /auto on, watches, automatic buys, automatic exits and ordinary order
   commands cannot place trades in this build. Public research continues.

## Test

- Send /teststatus. If a prior emergency stop is active, /resumecheck allows
  previews only. It cannot unlock an already used test.
- Wait for /universe to show fresh market data, then send /test2.
  The bot chooses the highest estimated win probability among up to six leading
  supported quotes with current rules, liquidity and risk checks. This is a
  manually approved test and can use unvalidated forecasts, negative expected
  returns or quotes outside the automated strategy's entry window.
- Read the ticker, YES/NO side, rule, quantity, estimated cost and fees. Check
  the full settlement terms in Kalshi. To place that specific LIVE order, send
  the exact /confirm2 code shown in the preview within 45 seconds.
  /stop discards the preview. If stale, use /test2 again only before submission.
- Send /teststatus and check Kalshi order history and positions. FILLED means
  the exchange reported a positive fill. NO FILL is not a trade. An unknown
  response requires direct verification. No blind retry. /stop cannot reverse
  an already transmitted order or liquidate a position.

One fill-or-kill limit buy at most per persistent database. The total budget
is $2 including a minimum 20-cent reserve per contract, so the actual debit
can be less. Standard quadratic taker fees only. No additional deposits,
reinvestment, sell orders or automatic retries. A filled position is left
to settle unless you independently manage it in Kalshi. The normal daily
loss, combined exposure, prior-order and account checks are retained.

A durable unique proposal is recorded before the final approval checks.
Even a rejected or interrupted attempt after that point can consume the test.
The lock survives restart on the same volume. Do not reset or replace the
database. This limit cannot constrain other workers or orders sent elsewhere.

## Verification

Run python -m unittest discover offline with the original dependencies.
Test transports are simulated. Real credentials, live execution, fills, fees,
Railway deployment and Telegram delivery have not been verified.
