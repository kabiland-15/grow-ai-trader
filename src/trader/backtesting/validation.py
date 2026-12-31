"""Overfitting prevention: train/test split, walk-forward validation, and sensitivity checks."""

from __future__ import annotations

from typing import Any

from trader.backtesting.engine import BacktestingEngine
from trader.domain.models import Candle, OptionSnapshot
from trader.market_data.instrument_master import InstrumentMaster


def train_test_split_by_date(
    candles: list[Candle], train_ratio: float = 0.7
) -> tuple[list[str], list[str]]:
    days = sorted({c.timestamp.strftime("%Y-%m-%d") for c in candles})
    if len(days) < 2:
        return days, []
    split_idx = max(1, min(len(days) - 1, int(len(days) * train_ratio)))
    return days[:split_idx], days[split_idx:]


def run_walk_forward_validation(
    engine: BacktestingEngine,
    strategy_name: str,
    candles: list[Candle],
    option_snapshots: list[OptionSnapshot],
    instrument_master: InstrumentMaster,
    train_ratio: float = 0.7,
    interval: str = "5minute",
) -> dict[str, Any]:
    train_days, test_days = train_test_split_by_date(candles, train_ratio=train_ratio)
    train_set, test_set = set(train_days), set(test_days)

    in_sample = engine.run(
        strategy_name=strategy_name,
        candles=[c for c in candles if c.timestamp.strftime("%Y-%m-%d") in train_set],
        option_snapshots=[s for s in option_snapshots if s.timestamp.strftime("%Y-%m-%d") in train_set],
        instrument_master=instrument_master,
        interval=interval,
    )
    out_of_sample = engine.run(
        strategy_name=strategy_name,
        candles=[c for c in candles if c.timestamp.strftime("%Y-%m-%d") in test_set],
        option_snapshots=[s for s in option_snapshots if s.timestamp.strftime("%Y-%m-%d") in test_set],
        instrument_master=instrument_master,
        interval=interval,
    )
    return {
        "strategy_name": strategy_name,
        "train_days": train_days,
        "test_days": test_days,
        "in_sample": in_sample["metrics"],
        "out_of_sample": out_of_sample["metrics"],
    }


def run_cost_sensitivity(
    engine: BacktestingEngine,
    strategy_name: str,
    candles: list[Candle],
    option_snapshots: list[OptionSnapshot],
    instrument_master: InstrumentMaster,
    slippage_bps_grid: list[float] | None = None,
    interval: str = "5minute",
) -> list[dict[str, Any]]:
    grid = slippage_bps_grid or [0.0, 5.0, 10.0, 20.0]
    results: list[dict[str, Any]] = []
    for bps in grid:
        res = engine.run(
            strategy_name=strategy_name,
            candles=candles,
            option_snapshots=option_snapshots,
            instrument_master=instrument_master,
            interval=interval,
            slippage_bps=bps,
        )
        m = res["metrics"]
        results.append(
            {
                "slippage_bps": bps,
                "net_pnl": m["net_pnl"],
                "gross_pnl": m["gross_pnl"],
                "total_costs": m["total_costs"],
                "win_rate": m["win_rate"],
                "sharpe_ratio": m["sharpe_ratio"],
            }
        )
    return results


def run_parameter_sensitivity(
    engine: BacktestingEngine,
    strategy_name: str,
    candles: list[Candle],
    option_snapshots: list[OptionSnapshot],
    instrument_master: InstrumentMaster,
    param_name: str,
    values: list[Any],
    interval: str = "5minute",
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for val in values:
        res = engine.run(
            strategy_name=strategy_name,
            candles=candles,
            option_snapshots=option_snapshots,
            instrument_master=instrument_master,
            interval=interval,
            strategy_param_overrides={param_name: val},
        )
        m = res["metrics"]
        results.append(
            {
                "param": param_name,
                "value": val,
                "total_trades": m["total_trades"],
                "net_pnl": m["net_pnl"],
                "win_rate": m["win_rate"],
                "profit_factor": m["profit_factor"],
                "max_drawdown": m["max_drawdown"],
            }
        )
    return results
