> Historical results only. This automatic release is untested and supersedes the approval mechanism below. See README.md.

# HELIX 619 readiness • 20 December 2026 UTC

**Blocked for real-money operation.** Based on GitHub main 0993ce0fa07578aabdbbf0ef4ebb56b43cd2ab51 and the preceding multi-market worker. The one-buy entry point and tests were superseded by continuous operation and a migration test. No GitHub push, deployment, private account call, Telegram delivery or real order occurred.

## Verified locally

149 tests passed with mocked execution. Includes concurrent discovery, repeated evaluation, fee math, simulated signed buys and exits, mock approval versus missing approval, combined exposure, daily halt, duplicate protection, uncertain reconciliation, retained stop and morning scheduling. Procfile and railway.json preserved. No private data included.

Public smoke test with fresh NFL schedule and temporary database queried a rotating subset of a 17,833-series filtered catalog. 37 then 36 series, 1,452 then 1,390 scored sides, 12.68 and 10.67 seconds, no qualifiers. Two series reads failed each cycle. See public-verification.txt. Polling targets 15 seconds between cycle starts with at least two seconds rest and 10 seconds between account checks. Latency varies. Public polling is not a streaming feed. The isolated scans do not run overnight or update a deployed worker.

Chronological BTC and ETH replay used 8,536 contracts each, 25,049 side observations. Baseline profit-taking, hold and advanced replays all recorded zero trades. Win rate undefined. Net, paid fees, slippage and realized drawdown all zero dollars because there were no fills. Among 17,052 scored forecasts the online Brier score was 0.163245 versus incumbent 0.163449 and market midpoint 0.162610. Lower is better. No demonstrated edge over the market. See backtest-results.json and online-seed.json. Legacy sensitivity and review files are offline historical diagnostics only.

## Coverage

- BTC and ETH have archived inputs and prospective learning. Other crypto uses available data only. None validated.
- NFL, NBA, college and other sports have rotating research and generic pricing where possible. NFL snapshot below. No certified model, official active-player feed or combination execution.
- Indexes, commodities, weather, politics, elections and other categories have discovery with varying research support. Some use book estimates only. No independently validated models. Stock indicators are retained but no matching stock-price series appeared in the verification scans.
- All trading uses a fixed 85% floor, 100 observations and 100 prospective qualifying labels, positive conservative return and a separate audit gate. No automatic reduction. The 20-cent per-contract sizing reserve is distinct from modeled quadratic fees. Standard maximum $2 including reserved fees, $5 observed daily equity loss cutoff Central, 25% combined exposure. Resting orders block entries. A $2 cash cushion plus $2 per later Sunday window is reserved. Same-event duplicates blocked. Unknown orders remain blocked until matched. No withdrawal calls. Unexplained cash outflows can conservatively trigger a halt.

## NFL snapshot

Public ESPN scoreboard for 20261220 matched all 3,195 open Kalshi listings sampled around 04:38 UTC. Central kickoffs were noon MIA–GB, IND–TEN, CLE–NYG, BAL–PIT, NO–TB, ATL–WSH, CIN–CAR, JAX–HOU. 3:05 PM NYJ–ARI. 3:25 PM DEN–LV and DAL–LAR. 7:20 PM DET–MIN. Recheck schedule changes.

sunday.csv contains 758 lines of research at or below observed median production across 100 early, 43 afternoon and 12 evening player names. Source inputs were Kalshi series KXNFLPASSYDS, KXNFLRSHYDS, KXNFLREC and KXNFLRECYDS, ESPN injuries, nflverse weekly regular season logs through week 14 and 2025, and available nflverse Next Gen Stats. Hit ratios use games with logged statistics, potentially overstating availability. Name matches, injury data and displayed asks are provisional. No official active confirmation, complete snap participation, rookie college adjustment or venue weather verification. The dated CSV is a snapshot, not a recurring scouting service. Raw temporary NFL source downloads are not included.

Of 1,000 open combination listings sampled, two had matching allowed legs and shared game histories. One used the same player. Burrow 225+ passing and Higgins 70+ receiving hit together in 4/11 shared games versus 33.1% implied by multiplying individual frequencies. Neither meets sample requirements. See combinations.csv.

## Remaining blockers

Independent release approvals are empty for both entry and exit. No independently validated discretionary loss exit or general cross-event correlation model. Existing holdings need manual oversight. Historical replay does not verify live fee rounding, executable depth, profits, settlement terms or exchange acknowledgments. Validate those, actual account-wide reconciliation, balances, transfer baselines, missed fills during downtime, Telegram delivery, Railway persistence, restart behavior and long-duration reliability before enabling live operation. The daily report uses available position fields and cannot certify complete realized history. Verify performance against full account statements. The 7 AM NFL list is specific to Dec 20. Network errors, unmatched schedules, limited catalog coverage, incomplete provider data and stale quotes may prevent scoring. This build has no continuous runtime until deployed.
