# HELIX repair — partial production maintenance
- ESPN schedule discovery now tries a bounded date range, two hosts and explicit HTTP status logging, with a short cached fallback.
- Public discovery errors report HTTP status; research SQLite busy timeout increased; stock title lookup tolerates missing titles.
- Existing live execution, limits, rule verification, player availability and calibration gates unchanged.
- Syntax compilation only; no authenticated API calls or live orders performed. Settlement equivalence, player availability, model calibration and actual database failure remain unresolved. No guarantee of eligible trades.
- Deploy only after reviewing changes. Existing Railway environment and persistent volume required. LIVE_TRADING_ENABLED=true is the existing live switch; /stop remains available.
