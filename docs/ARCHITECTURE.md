# Architecture Overview — Grow AI Trader

AI-powered automated NIFTY F&O intraday trading platform built on **Groww Trade API (`growwapi`)**, **Tauric Research TradingAgents**, **FastAPI**, **MySQL 8**, **Redis**, and **React + TypeScript**.

## Core Architectural Principles

1. **Same Pipeline Everywhere**: Historical market replay, live paper trading, and live automated execution execute through the exact same `TradingPipeline`:
   - `CandleBuilder`
   - `IndicatorEngine`
   - `ResearchContextBuilder` & `ResearchScheduler`
   - `StrategyEngine`
   - `OptionsSelector`
   - `RiskEngine` (deterministic, final authority)
   - `PositionManager`
   - Only the **Clock**, **DataProvider**, and **ExecutionAdapter** are swapped via dependency inversion.

2. **Three Mutually Exclusive Trading Modes**:
   | Mode | Clock | Data Provider | Execution Adapter | Default |
   | :--- | :--- | :--- | :--- | :--- |
   | `HISTORICAL_REPLAY` | `ReplayClock` | `HistoricalDataProvider` | `SimulatedBroker` | **YES** |
   | `LIVE_PAPER` | `SystemClock` | `GrowwLiveDataProvider` | `SimulatedBroker` | No |
   | `LIVE_AUTO` | `SystemClock` | `GrowwLiveDataProvider` | `GrowwExecutionAdapter` | **DISABLED** |

3. **Strict No-Look-Ahead Guarantee**:
   - At simulated time `T`, `HistoricalDataProvider` only releases events where `event_timestamp <= T`.
   - `IndicatorEngine` consumes strictly historical/closed candles `<= T`.
   - `OptionsSelector` evaluates only option contracts valid and active at `T` with data timestamps `<= T`.
   - When historical Greeks/bid-ask are absent, they are **never invented**; missing fields are explicitly surfaced in the pre-replay `DataCompletenessReport`.

4. **AI Isolation & Deterministic Risk Authority**:
   - `TauricResearchAdapter` runs asynchronously on configurable schedules or market-regime transitions — never on every tick.
   - AI agents have **zero access** to broker credentials or order APIs.
   - All outputs are strict Pydantic JSON schemas with bias, confidence, evidence, contradicting evidence, risks, missing information, timestamp, and data references.
   - Confidence is **never** treated as a probability of profit.
   - `RiskEngine` validates every order deterministically and has final veto power.

5. **Order Safety & Crash Recovery**:
   - Every order carries a unique idempotent `order_reference_id` persisted in MySQL before transmission.
   - Network timeouts transition orders to `UNKNOWN_RECONCILIATION` — never blindly retried.
   - Broker order-book and position reconciliation run on startup, periodically, and after any uncertain state.
   - Emergency `KillSwitch` blocks new entries, cancels eligible pending entry orders, monitors open positions, and executes configured safe-exit policy.

## Data Flow

```text
  [GrowwLiveDataProvider / HistoricalDataProvider]
                        |
                        v
                 [CandleBuilder]
                        |
                        v
                [IndicatorEngine] -----> [Redis Latest State]
                        |
          +-------------+-------------+
          |                           |
          v                           v
 [ResearchScheduler]          [StrategyEngine]
  (Tauric TradingAgents)       (Trend / Breakout / MeanRev)
          |                           |
          +-----> [Signal Context] <--+
                        |
                        v
                [OptionsSelector]  (dynamic from InstrumentMaster)
                        |
                        v
                   [RiskEngine]    (final deterministic veto)
                        |
                        v
     [SimulatedBroker / GrowwExecutionAdapter]
                        |
                        v
        [PositionManager + Reconciler]
                        |
                        v
       [MySQL 8 Source of Truth + AuditLog]
                        |
                        v
     [FastAPI REST + WebSocket] -> [React + TS Dashboard]
```

## Storage Responsibilities

- **MySQL 8 (Durable Source of Truth)**: All normalized tables (`instruments`, `historical_candles`, `option_contracts`, `option_snapshots`, `research_reports`, `market_regimes`, `strategies`, `strategy_configurations`, `strategy_signals`, `risk_decisions`, `orders`, `order_events`, `positions`, `trades`, `replay_sessions`, `replay_events`, `backtest_results`, `daily_pnl`, `system_events`, `audit_logs`). Managed via SQLAlchemy 2.0 + Alembic.
- **Redis (Hot State & Pub/Sub)**: Latest prices, latest candles, market snapshot cache, temporary execution lock keys (duplicate prevention), WebSocket event fan-out.
- **Local Parquet/JSON Cache**: Downloaded historical candle datasets cached on disk to prevent redundant Groww API calls.
