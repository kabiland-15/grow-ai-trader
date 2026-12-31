# Historical Market Replay Engine

The replay engine reproduces a previous NSE intraday session chronologically using the **exact same trading pipeline** as live paper/auto modes.

## Components
- `ReplayClock`: Deterministic simulated clock. Every strategy, indicator, option selector, research report, risk check, and order reads `clock.now()` instead of `datetime.now()`.
- `HistoricalDataProvider`: Streams events ordered deterministically by `(timestamp, event_priority, sequence_id)`. Strictly hides all data with `timestamp > clock.now()`.
- `DataCompletenessReport`: Generated before every replay to verify candle continuity, missing intervals, option contract coverage, OI availability, Greeks availability, and bid/ask availability.
- `SimulatedBroker`: Models slippage, brokerage, STT, exchange transaction charges, GST, SEBI turnover fee, stamp duty, bid-ask spread, order latency, partial fills, margin checks, and rejections.

## Ambiguous Intrabar Fill Policy
When replay operates on OHLC candles (not tick-by-tick order book data), both stop-loss and target levels may lie inside the same candle `[low, high]`. Because true intrabar sequence is unknown:
- Default policy is `STOP_LOSS_FIRST` (conservative).
- The trade/fill record is explicitly flagged with `ambiguous_intrabar=True` and `fill_assumption="CONSERVATIVE_SL_FIRST"`.

## Fact vs. Estimate Distinction
Every replay report labels:
- **Historical Market Facts**: Candle OHLCV/OI from Groww historical API.
- **Simulated Order Fills**: Computed prices incorporating spread/slippage/latency rules.
- **Estimated Transaction Costs**: Derived from `config/charges_india.yaml`.
- **Assumptions & Missing Data**: Missing Greeks, missing bid/ask depth, intrabar ambiguity count.
