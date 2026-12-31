# Operations Runbook

## Startup Recovery Procedure
1. Application starts in `HISTORICAL_REPLAY` mode unless `TRADING_MODE` is explicitly configured.
2. `LIVE_AUTO` cannot activate unless `ENABLE_LIVE_AUTO=true` AND an authenticated operator executes `/api/v1/trading/live/activate` with explicit compliance confirmation flags.
3. On startup in `LIVE_PAPER` or `LIVE_AUTO`, the system executes `BrokerReconciler.reconcile()`:
   - Fetches open orders & positions from Groww.
   - Compares against MySQL durable state.
   - If any discrepancy exists, **new entries are blocked** and an alert is emitted.

## Kill Switch Procedure
1. Trigger via Dashboard emergency button or `POST /api/v1/risk/kill-switch/activate`.
2. Immediate effects:
   - All new entry orders rejected by `RiskEngine`.
   - Eligible pending entry orders cancelled.
   - Open positions continue to be monitored.
   - If policy is `SQUARE_OFF`, emergency market/limit exit orders are submitted and tracked.
   - Every action written to append-only `audit_logs`.
3. Reset requires explicit operator action with reason logged.

## Database Backup & Restore
- Backup: `./scripts/backup_mysql.sh`
- Migrations: `alembic upgrade head`
- Verification: `python scripts/check_env.py`
