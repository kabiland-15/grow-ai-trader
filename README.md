# Grow AI Trader — NIFTY F&O Automated Trading Platform

Production-engineered AI-assisted algorithmic trading platform for Indian NSE F&O intraday trading using:

- **Groww Trade API (`growwapi`)** — only broker integration in v1
- **Tauric Research TradingAgents** — multi-agent financial research adapter (informational only; zero order-API access)
- **Historical Market Replay Engine** — deterministic `ReplayClock`, zero look-ahead, realistic conservative fills & Indian F&O charges
- **Event-Driven Backtesting** — train/test split, walk-forward validation, parameter & slippage sensitivity
- **Deterministic Risk Engine** — final veto authority, broker reconciliation, global emergency kill switch
- **FastAPI + React + TypeScript Dashboard** — 15 pages with WebSockets, operator authentication, and Replay console
- **MySQL 8 + Redis** — normalized durable source of truth (20 tables via SQLAlchemy 2.0 + Alembic) + Redis hot cache

## Safety Defaults
- Default mode: `HISTORICAL_REPLAY`
- `ENABLE_LIVE_AUTO=false` by default — deployment never enables live real-money trading
- Explicit operator activation + compliance checklist + static IP whitelisting + Groww credentials required for `LIVE_AUTO`
- No AI agent ever receives Groww credentials or order placement functions

## Quickstart (Local Development)

### Backend
```bash
uv venv --python 3.11 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
# Optional live SDKs:
# uv pip install -e ".[groww,tauric,parquet]"

cp .env.example .env
alembic upgrade head
pytest
uvicorn trader.api.app:app --reload --port 8000
```

### Frontend Dashboard
```bash
cd frontend
npm install
npm run dev
```

### CLI Workflows
```bash
python scripts/check_env.py
python scripts/run_replay_cli.py --date 2025-11-20 --compare
python scripts/run_backtest_cli.py --strategy trend_following --days 12
```

### Docker Compose Deployment
```bash
cp .env.example .env
docker compose up -d --build
```

## Documentation
- [ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [GROWW_INTEGRATION.md](docs/GROWW_INTEGRATION.md)
- [TAURIC_INTEGRATION.md](docs/TAURIC_INTEGRATION.md)
- [HISTORICAL_REPLAY.md](docs/HISTORICAL_REPLAY.md)
- [COMPLIANCE_AND_DEPLOYMENT.md](docs/COMPLIANCE_AND_DEPLOYMENT.md)
- [RUNBOOK.md](docs/RUNBOOK.md)
