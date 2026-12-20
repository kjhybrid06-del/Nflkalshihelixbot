# Existing volume recovery

This untested local update does not change your plan or increase your allowance. It can spend existing Railway credits when deployed. It includes the database recovery build. Stop trading and back up the volume before deployment. Keep one worker, the existing volume and all credentials. Set LIVE_TRADING_ENABLED=false during recovery because a saved STOP might not have persisted on a full disk.

Startup moves only recognized public Next Gen CSV caches to temporary storage after matching checksums. These can be downloaded again. SQLite checkpoints its own journals. The unused latest quote cache is cleared in small transactions and no longer populated. This preserves the trading journal, observations, paper forecasts, model states and historical archive. Temporary files can disappear on restart.

Read the HELIX storage lines in Railway deploy logs. Reusable model pages help the model database only. They do not increase filesystem free space. The worker blocks order writes below 2 MiB free. If available space stays near zero, stop the worker and preserve the volume. A backed-up offline migration may be necessary. Do not delete database files, WAL files or the volume. Storage needs will continue growing with new observations. No indefinite free hosting or capacity guarantee.
