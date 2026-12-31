from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from tests.mocks.mock_groww import MockGrowwSDK

from trader.backtesting.engine import BacktestingEngine
from trader.backtesting.validation import run_cost_sensitivity, run_walk_forward_validation
from trader.market_data.groww_auth import GrowwAuthManager
from trader.market_data.groww_client import GrowwClientWrapper
from trader.market_data.historical_fetcher import HistoricalDataFetcher
from trader.replay.sample_data import generate_multi_day_dataset

IST = ZoneInfo("Asia/Kolkata")


def test_historical_fetcher_caches_and_avoids_duplicate_downloads(test_settings, tmp_path):
    mock_sdk = MockGrowwSDK()
    client = GrowwClientWrapper(test_settings, GrowwAuthManager(test_settings, sdk_cls=MockGrowwSDK), sdk_instance=mock_sdk)
    fetcher = HistoricalDataFetcher(client, cache_dir=tmp_path)

    s = datetime(2025, 11, 20, 9, 15, tzinfo=IST)
    e = datetime(2025, 11, 20, 15, 30, tzinfo=IST)
    c1 = fetcher.fetch_candles("NSE-NIFTY", s, e, interval="5minute")
    assert len(c1) == 2
    assert mock_sdk.candle_calls == 1

    # Second call MUST hit disk cache
    c2 = fetcher.fetch_candles("NSE-NIFTY", s, e, interval="5minute")
    assert len(c2) == 2
    assert mock_sdk.candle_calls == 1


def test_backtesting_and_walk_forward_validation(test_settings, test_config):
    candles, snaps, master = generate_multi_day_dataset(num_days=6, interval="5minute")
    bt = BacktestingEngine(test_settings, test_config)
    res = bt.run("trend_following", candles, snaps, master, interval="5minute")
    assert "metrics" in res
    assert "disclaimer" in res

    wf = run_walk_forward_validation(bt, "trend_following", candles, snaps, master)
    assert len(wf["train_days"]) >= 1
    assert len(wf["test_days"]) >= 1

    sens = run_cost_sensitivity(bt, "trend_following", candles, snaps, master, [0.0, 10.0])
    assert len(sens) == 2
