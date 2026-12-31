from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from trader.domain.enums import OptionType
from trader.indicators.engine import IndicatorEngine
from trader.logging_setup import redact_string, redact_value
from trader.market_data.candle_builder import CandleBuilder
from trader.market_data.historical_fetcher import compute_date_chunks
from trader.options.greeks import estimate_greeks_bs, estimate_implied_vol
from trader.replay.sample_data import generate_synthetic_session

IST = ZoneInfo("Asia/Kolkata")


def test_secret_redaction():
    assert "[REDACTED]" in redact_string("Authorization: Bearer abc.def.ghi")
    assert "supersecret" not in redact_string("api_secret=supersecret")
    red = redact_value({"api_key": "k123", "groww_access_token": "t999", "normal": "ok"})
    assert red["api_key"] == "[REDACTED]"
    assert red["groww_access_token"] == "[REDACTED]"
    assert red["normal"] == "ok"


def test_candle_builder_rolls_on_interval_boundary():
    cb = CandleBuilder(interval="5minute")
    t0 = datetime(2025, 11, 20, 9, 15, 10, tzinfo=IST)
    t1 = datetime(2025, 11, 20, 9, 18, 0, tzinfo=IST)
    t2 = datetime(2025, 11, 20, 9, 20, 5, tzinfo=IST)

    assert cb.on_tick("NSE-NIFTY", 24500.0, t0, volume_delta=100) is None
    assert cb.on_tick("NSE-NIFTY", 24525.0, t1, volume_delta=200) is None
    closed = cb.on_tick("NSE-NIFTY", 24510.0, t2, volume_delta=50)
    assert closed is not None
    assert closed.open == 24500.0
    assert closed.high == 24525.0
    assert closed.close == 24525.0
    assert closed.volume == 300
    assert closed.is_closed is True


def test_indicator_engine_computes_all_indicators_no_nan():
    candles, _, _ = generate_synthetic_session(interval="5minute", scenario="trend_up")
    eng = IndicatorEngine()
    snap = eng.compute_snapshot(candles)
    assert snap is not None
    assert snap.ema_9 is not None
    assert snap.ema_21 is not None
    assert snap.vwap is not None
    assert snap.rsi_14 is not None and 0.0 <= snap.rsi_14 <= 100.0
    assert snap.macd is not None and snap.macd_signal is not None
    assert snap.atr_14 is not None and snap.atr_14 > 0
    assert snap.realized_volatility is not None


def test_historical_chunking_honors_groww_limits():
    start = datetime(2025, 1, 1, 9, 15, tzinfo=IST)
    end = datetime(2025, 3, 15, 15, 30, tzinfo=IST)
    chunks_5m = compute_date_chunks(start, end, "5minute")
    assert len(chunks_5m) == 3  # 73 days / 30 days max
    chunks_15m = compute_date_chunks(start, end, "15minute")
    assert len(chunks_15m) == 1  # <= 90 days max


def test_black_scholes_greeks_tagged_as_estimated():
    g = estimate_greeks_bs(24500.0, 24500.0, 5.0 / 365.0, OptionType.CE, implied_vol=0.15)
    assert g.is_estimated is True
    assert g.delta is not None and 0.45 < g.delta < 0.60
    assert g.theta is not None and g.theta < 0
    iv = estimate_implied_vol(140.0, 24500.0, 24500.0, 5.0 / 365.0, OptionType.CE)
    assert iv is not None and 0.05 < iv < 0.50
