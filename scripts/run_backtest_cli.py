"""CLI runner for Event-Driven Backtesting & Walk-Forward Validation."""

from __future__ import annotations

import argparse
import json

from trader.backtesting.engine import BacktestingEngine
from trader.backtesting.validation import run_cost_sensitivity, run_walk_forward_validation
from trader.config import get_platform_config, get_settings
from trader.replay.sample_data import generate_multi_day_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NIFTY strategy backtest")
    parser.add_argument("--strategy", default="trend_following")
    parser.add_argument("--days", type=int, default=12)
    parser.add_argument("--interval", default="5minute")
    args = parser.parse_args()

    settings = get_settings()
    cfg = get_platform_config()
    candles, snaps, master = generate_multi_day_dataset(num_days=args.days, interval=args.interval)
    bt = BacktestingEngine(settings, cfg)
    res = bt.run(args.strategy, candles, snaps, master, interval=args.interval)
    wf = run_walk_forward_validation(bt, args.strategy, candles, snaps, master, interval=args.interval)
    cs = run_cost_sensitivity(bt, args.strategy, candles, snaps, master, interval=args.interval)
    print(json.dumps({"metrics": res["metrics"], "walk_forward": wf, "cost_sensitivity": cs}, indent=2))


if __name__ == "__main__":
    main()
