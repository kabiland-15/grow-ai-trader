"""CLI runner for Historical Market Replay."""

from __future__ import annotations

import argparse
import json

from trader.config import get_platform_config, get_settings
from trader.replay.engine import HistoricalReplayEngine
from trader.replay.sample_data import generate_synthetic_session


def main() -> None:
    parser = argparse.ArgumentParser(description="Run deterministic NIFTY historical replay")
    parser.add_argument("--date", default="2025-11-20")
    parser.add_argument("--interval", default="5minute")
    parser.add_argument("--scenario", default="trend_and_reversal")
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    cfg = get_platform_config()
    candles, snaps, master = generate_synthetic_session(
        trading_date=args.date, interval=args.interval, scenario=args.scenario
    )
    eng = HistoricalReplayEngine(
        settings=settings,
        config=cfg,
        trading_date=args.date,
        interval=args.interval,
        candles=candles,
        option_snapshots=snaps,
        instrument_master=master,
    )
    snap = eng.run_to_completion()
    out = {"summary": snap["summary"], "completeness": snap["completeness_report"]}
    if args.compare:
        out["comparison"] = eng.run_comparison()
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
