See UPDATE.md for this release, deployment notes and limitations. /learning reports settlement learning.

Public read diagnostics update based on GitHub 495d84c. Untested. Railway reports HTTP status, retries, cooldowns and scan rejection counts. Only discovery GET requests retry. Order handling is unchanged.

# HELIX 619 automatic worker

**Untested release. Deployment with LIVE_TRADING_ENABLED=true can spend real money immediately if existing evidence qualifies.** No separate reviewer key, approval files, manual arm or routine Telegram commands are required. The worker now uses internal forward validation instead of an external sign-off. This is not independent third-party validation.

Keep a single Railway worker running python bot.py with the original persistent volume, HELIX_DB_PATH, private Telegram credentials and Kalshi credentials. Back up the stopped database with its WAL files. Replace the old worker files together and keep the compressed data intact. Do not run two copies. Keep secrets out of GitHub. Leave the existing Railway variables in place. The live switch is LIVE_TRADING_ENABLED=true. False selects learning only. The worker starts when deployed.

Live startup supersedes older auto_preference off and learn settings. Plain stop, STOP or /stop creates an owner stop that survives restarts. If that stop is already saved, resume or /resume clears it and starts automatic operation. /stop stops new bot orders including exits, without canceling submitted orders or liquidating holdings. /status is optional. If Telegram fails, stop the Railway service directly.

The $5 cutoff uses observed account equity loss from the first daily reading adjusted for deposits. It blocks new entries through Central midnight, even if equity rebounds. Open positions can still lose money. This is not a guaranteed maximum loss. Profit exits remain eligible. No new order is sent during unknown submissions or stale control connectivity.

Qualification requires the 85% floor, 100 training observations, 100 qualifying holdout results, conservative positive net value, a supported feature model and the latest completed 14-day review passing at 85%. Reviews require at least 25 confirmed outcomes per week and positive results in both weeks, beating the market Brier score. The prior 75% review table is preserved but ignored. The new review table uses existing observations. Qualification may never occur. NFL remains research only without official availability verification. Unsupported categories remain research only. The $2 ceiling including reserve and 25% combined exposure limit remain.

No separate signing file is used. The former approvals619.py and APPROVALS.md are obsolete. Existing pre-upgrade positions lacking forward evidence require manual oversight. READINESS.md is historical evidence only.
