"""Pre-replay Data Completeness Report flagging missing Greeks, bid/ask, OI, and gaps."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from trader.domain.models import Candle, DataCompletenessReport, OptionSnapshot
from trader.market_data.historical_fetcher import INTERVAL_MINUTES

IST = ZoneInfo("Asia/Kolkata")


def build_completeness_report(
    underlying: str,
    trading_date: str,
    interval: str,
    underlying_candles: list[Candle],
    option_snapshots: list[OptionSnapshot],
) -> DataCompletenessReport:
    minutes = INTERVAL_MINUTES.get(interval, 5)
    base_date = datetime.strptime(trading_date, "%Y-%m-%d").replace(tzinfo=IST)
    session_open = base_date.replace(hour=9, minute=15, second=0, microsecond=0)
    session_close = base_date.replace(hour=15, minute=30, second=0, microsecond=0)

    expected_ts: list[datetime] = []
    cur = session_open
    while cur < session_close:
        expected_ts.append(cur)
        cur += timedelta(minutes=minutes)

    present_ts = {c.timestamp.astimezone(IST).replace(second=0, microsecond=0) for c in underlying_candles}
    missing = [ts.strftime("%H:%M") for ts in expected_ts if ts not in present_ts]

    has_volume = any(c.volume > 0 for c in underlying_candles) or any(s.volume > 0 for s in option_snapshots)
    has_oi = any(c.open_interest is not None for c in underlying_candles) or any(
        s.open_interest is not None for s in option_snapshots
    )
    has_greeks = any(
        s.greeks is not None and s.greeks.delta is not None and not s.greeks.is_estimated
        for s in option_snapshots
    )
    has_bid_ask = any(s.bid is not None and s.ask is not None for s in option_snapshots)
    contracts = {s.groww_symbol for s in option_snapshots}

    warnings: list[str] = []
    assumptions: list[str] = []

    if missing:
        warnings.append(f"Missing {len(missing)} of {len(expected_ts)} expected {interval} underlying candles.")
    if not contracts:
        warnings.append("No historical option contract data available for this session.")
    if not has_greeks:
        warnings.append(
            "Historical broker Greeks are unavailable (Groww exposes Greeks for live quotes only)."
        )
        assumptions.append(
            "Any Delta/Gamma/Theta/Vega displayed during replay are Black-Scholes ESTIMATES labeled is_estimated=True."
        )
    if not has_bid_ask:
        warnings.append("Historical bid/ask order-book depth is unavailable.")
        assumptions.append(
            "Simulated fills apply configured spread and slippage assumptions around candle/LTP prices."
        )
    if not has_oi:
        warnings.append("Open Interest data is unavailable for this dataset.")

    completeness_pct = (
        round((len(present_ts) / len(expected_ts)) * 100.0, 2) if expected_ts else 0.0
    )

    return DataCompletenessReport(
        underlying=underlying,
        trading_date=trading_date,
        interval=interval,
        underlying_candle_count=len(underlying_candles),
        expected_candle_count=len(expected_ts),
        missing_intervals=missing[:30],
        option_contracts_available=len(contracts),
        option_candles_available=len(option_snapshots),
        has_volume=has_volume,
        has_open_interest=has_oi,
        has_historical_greeks=has_greeks,
        has_historical_bid_ask=has_bid_ask,
        has_historical_option_chain_snapshots=bool(contracts),
        completeness_pct=min(100.0, completeness_pct),
        warnings=warnings,
        assumptions=assumptions,
        can_test_underlying_signals=len(underlying_candles) >= 25,
        can_test_option_execution=bool(contracts) and len(underlying_candles) >= 25,
    )
