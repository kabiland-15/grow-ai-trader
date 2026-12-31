"""Event-driven BacktestingEngine running the exact same pipeline per historical date."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from trader.backtesting.metrics import compute_performance_metrics
from trader.config import PlatformConfig, Settings
from trader.domain.models import Candle, OptionSnapshot, TradeRecord
from trader.market_data.instrument_master import InstrumentMaster
from trader.replay.engine import HistoricalReplayEngine


class BacktestingEngine:
    """Runs zero-look-ahead multi-day backtests reusing HistoricalReplayEngine & TradingPipeline."""

    def __init__(self, settings: Settings, config: PlatformConfig) -> None:
        self.settings = settings
        self.config = config

    def run(
        self,
        strategy_name: str,
        candles: list[Candle],
        option_snapshots: list[OptionSnapshot],
        instrument_master: InstrumentMaster,
        underlying: str = "NIFTY",
        interval: str = "5minute",
        initial_capital: float = 200_000.0,
        slippage_bps: float | None = None,
        strategy_param_overrides: dict[str, Any] | None = None,
        use_ai_filter: bool = False,
    ) -> dict[str, Any]:
        run_id = f"bt-{uuid.uuid4().hex[:10]}"

        cfg = self.config.model_copy(deep=True)
        if slippage_bps is not None:
            cfg.replay.default_slippage_bps = slippage_bps
        if strategy_param_overrides and strategy_name in cfg.strategies:
            cfg.strategies[strategy_name].update(strategy_param_overrides)
        if strategy_name in cfg.strategies:
            cfg.strategies[strategy_name]["enabled"] = True

        # Group strictly by trading day so each intraday session starts flat with zero leakage
        candles_by_day: dict[str, list[Candle]] = defaultdict(list)
        for c in candles:
            candles_by_day[c.timestamp.strftime("%Y-%m-%d")].append(c)

        snaps_by_day: dict[str, list[OptionSnapshot]] = defaultdict(list)
        for s in option_snapshots:
            snaps_by_day[s.timestamp.strftime("%Y-%m-%d")].append(s)

        all_trades: list[TradeRecord] = []
        running_capital = initial_capital
        days = sorted(candles_by_day.keys())

        for day in days:
            engine = HistoricalReplayEngine(
                settings=self.settings,
                config=cfg,
                underlying=underlying,
                trading_date=day,
                interval=interval,
                candles=candles_by_day[day],
                option_snapshots=snaps_by_day.get(day, []),
                instrument_master=instrument_master,
                initial_capital=running_capital,
                use_ai_filter=use_ai_filter,
                only_strategy=strategy_name,
            )
            engine.run_to_completion()
            day_trades = engine.position_manager.all_trades()
            all_trades.extend(day_trades)
            running_capital += sum(t.net_pnl for t in day_trades)

        metrics = compute_performance_metrics(all_trades, initial_capital=initial_capital)
        return {
            "run_id": run_id,
            "strategy_name": strategy_name,
            "underlying": underlying,
            "interval": interval,
            "start_date": days[0] if days else "",
            "end_date": days[-1] if days else "",
            "trading_days": len(days),
            "initial_capital": initial_capital,
            "final_capital": round(running_capital, 2),
            "slippage_bps": cfg.replay.default_slippage_bps,
            "use_ai_filter": use_ai_filter,
            "disclaimer": (
                "Backtest results are simulated estimates and do NOT guarantee future live profitability. "
                "Require out-of-sample validation and live paper trading before any real deployment."
            ),
            "metrics": metrics,
            "trades": [t.model_dump(mode="json") for t in all_trades],
        }
