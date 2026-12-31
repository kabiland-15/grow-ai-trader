from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from trader.domain.clock import ReplayClock
from trader.market_data.historical_data_provider import HistoricalDataProvider
from trader.replay.engine import HistoricalReplayEngine
from trader.replay.sample_data import generate_synthetic_session

IST = ZoneInfo("Asia/Kolkata")


def test_no_look_ahead_guarantee():
    candles, snaps, master = generate_synthetic_session(interval="5minute")
    mid_ts = candles[20].timestamp
    clock = ReplayClock(mid_ts)
    provider = HistoricalDataProvider(
        clock=clock,
        instrument_master=master,
        underlying_candles={"NSE-NIFTY:5minute": candles},
        option_snapshots=snaps,
    )
    visible = provider.get_underlying_candles("NSE-NIFTY", "5minute", limit=500)
    assert len(visible) == 21
    assert all(c.timestamp <= mid_ts for c in visible)

    chain = provider.get_option_chain("NIFTY", as_of=candles[-1].timestamp)
    # Even if caller passes a future as_of, provider caps strictly at ReplayClock.now()
    assert all(s.timestamp <= mid_ts for s in chain)


def test_replay_clock_refuses_backward_jump():
    t1 = datetime(2025, 11, 20, 10, 0, tzinfo=IST)
    t0 = datetime(2025, 11, 20, 9, 55, tzinfo=IST)
    clock = ReplayClock(t1)
    try:
        clock.advance_to(t0)
        assert False, "Expected ValueError when moving ReplayClock backward"
    except ValueError:
        pass


def test_replay_determinism_and_completeness_report(test_settings, test_config):
    candles, snaps, master = generate_synthetic_session(interval="5minute", scenario="trend_up", seed=77)
    r1 = HistoricalReplayEngine(
        settings=test_settings,
        config=test_config,
        candles=candles,
        option_snapshots=snaps,
        instrument_master=master,
    )
    s1 = r1.run_to_completion()

    r2 = HistoricalReplayEngine(
        settings=test_settings,
        config=test_config,
        candles=candles,
        option_snapshots=snaps,
        instrument_master=master,
    )
    s2 = r2.run_to_completion()

    assert s1["summary"]["realized_pnl"] == s2["summary"]["realized_pnl"]
    assert s1["summary"]["trades_count"] == s2["summary"]["trades_count"]
    assert s1["completeness_report"]["completeness_pct"] == 100.0
    assert s1["completeness_report"]["can_test_option_execution"] is True
    # Strict cash accounting invariant when flat
    if s1["summary"]["open_positions"] == 0:
        expected_cash = r1.initial_capital + s1["summary"]["realized_pnl"]
        assert abs(s1["summary"]["cash_available"] - expected_cash) < 0.05
    # Comparison works cleanly
    comp = r1.run_comparison()
    assert "strategy_only" in comp and "strategy_plus_ai" in comp
