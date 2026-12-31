"""Deterministic HistoricalReplayEngine with full playback controls & side-by-side comparison."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from trader.config import PlatformConfig, Settings
from trader.domain.clock import ReplayClock
from trader.domain.enums import ReplayState
from trader.domain.models import Candle, DataCompletenessReport, OptionSnapshot
from trader.execution.pipeline import TradingPipeline
from trader.execution.position_manager import PositionManager
from trader.execution.simulated_broker import SimulatedBroker
from trader.indicators.engine import IndicatorEngine
from trader.market_data.completeness import build_completeness_report
from trader.market_data.historical_data_provider import HistoricalDataProvider
from trader.market_data.instrument_master import InstrumentMaster
from trader.options.selector import OptionsSelector
from trader.research.context_builder import ResearchContextBuilder
from trader.research.scheduler import ResearchScheduler
from trader.research.tauric_adapter import TauricResearchAdapter
from trader.risk.engine import RiskEngine
from trader.risk.kill_switch import KillSwitch
from trader.strategies.registry import StrategyEngine, build_strategies


class HistoricalReplayEngine:
    """Replays a historical session through the exact same TradingPipeline as live trading."""

    def __init__(
        self,
        settings: Settings,
        config: PlatformConfig,
        underlying: str = "NIFTY",
        trading_date: str = "2025-11-20",
        interval: str = "5minute",
        candles: list[Candle] | None = None,
        option_snapshots: list[OptionSnapshot] | None = None,
        instrument_master: InstrumentMaster | None = None,
        speed: int = 10,
        start_time: str = "09:15",
        end_time: str = "15:30",
        use_ai_filter: bool = True,
        initial_capital: float | None = None,
        only_strategy: str | None = None,
    ) -> None:
        self.session_id = f"rep-{uuid.uuid4().hex[:10]}"
        self.settings = settings
        self.config = config
        self.underlying = underlying
        self.trading_date = trading_date
        self.interval = interval
        self.speed = speed if speed in config.replay.allowed_speeds else config.replay.default_speed
        self.start_time = start_time
        self.end_time = end_time
        self.use_ai_filter = use_ai_filter
        self.only_strategy = only_strategy
        self.initial_capital = initial_capital or config.replay.initial_capital

        self.all_candles = sorted(candles or [], key=lambda c: c.timestamp)
        self.filtered_candles = [
            c
            for c in self.all_candles
            if start_time <= c.timestamp.strftime("%H:%M") <= end_time
        ]
        self.option_snapshots = sorted(option_snapshots or [], key=lambda s: s.timestamp)
        self.instrument_master = instrument_master or InstrumentMaster()

        self.completeness_report: DataCompletenessReport = build_completeness_report(
            underlying=underlying,
            trading_date=trading_date,
            interval=interval,
            underlying_candles=self.filtered_candles,
            option_snapshots=self.option_snapshots,
        )

        # Group option snapshots by timestamp for fast point-in-time delivery
        self._snaps_by_ts: dict[datetime, list[OptionSnapshot]] = {}
        for s in self.option_snapshots:
            self._snaps_by_ts.setdefault(s.timestamp, []).append(s)

        init_ts = self.filtered_candles[0].timestamp if self.filtered_candles else datetime.now().astimezone()
        self.clock = ReplayClock(init_ts)
        self.data_provider = HistoricalDataProvider(
            clock=self.clock,
            instrument_master=self.instrument_master,
            underlying_candles={f"NSE-{underlying}:{interval}": self.all_candles},
            option_snapshots=self.option_snapshots,
        )
        self.broker = SimulatedBroker(
            clock=self.clock,
            initial_capital=self.initial_capital,
            slippage_bps=config.replay.default_slippage_bps,
            spread_bps=config.replay.default_spread_bps,
            order_latency_ms=config.replay.order_latency_ms,
            ambiguous_intrabar_policy=config.replay.ambiguous_intrabar_policy,
            charges=config.charges,
        )
        self.kill_switch = KillSwitch()
        self.risk = RiskEngine(config.risk, self.kill_switch)
        self.position_manager = PositionManager(config.replay.ambiguous_intrabar_policy)
        self.strategy_engine = StrategyEngine(build_strategies(config.strategies))
        self.pipeline = TradingPipeline(
            clock=self.clock,
            data_provider=self.data_provider,
            execution_adapter=self.broker,
            indicator_engine=IndicatorEngine(),
            strategy_engine=self.strategy_engine,
            options_selector=OptionsSelector(config.options),
            research_adapter=TauricResearchAdapter(settings, config.research),
            research_scheduler=ResearchScheduler(config.research),
            context_builder=ResearchContextBuilder(),
            risk_engine=self.risk,
            position_manager=self.position_manager,
            config=config,
            underlying=underlying,
            use_ai_filter=use_ai_filter,
        )

        self.state: ReplayState = ReplayState.IDLE
        self.cursor: int = 0
        self._processed_candles: list[Candle] = []
        self._chart_points: list[dict[str, Any]] = []
        self._pnl_curve: list[dict[str, Any]] = []
        self.comparison_summary: dict[str, Any] | None = None

    def set_speed(self, speed: int) -> None:
        if speed not in self.config.replay.allowed_speeds:
            raise ValueError(f"Unsupported replay speed {speed}. Allowed: {self.config.replay.allowed_speeds}")
        self.speed = speed

    def pause(self) -> None:
        if self.state == ReplayState.RUNNING:
            self.state = ReplayState.PAUSED

    def resume(self) -> None:
        if self.state in (ReplayState.IDLE, ReplayState.PAUSED):
            self.state = ReplayState.RUNNING

    def stop(self) -> None:
        self.state = ReplayState.STOPPED

    def restart(self) -> None:
        self.cursor = 0
        self._processed_candles.clear()
        self._chart_points.clear()
        self._pnl_curve.clear()
        self.state = ReplayState.IDLE
        if self.filtered_candles:
            self.clock.reset(self.filtered_candles[0].timestamp)
        self.broker.reset(self.initial_capital)
        self.risk.reset_daily_counters(self.trading_date)
        self.pipeline.reset_runtime()

    def step_candle(self) -> dict[str, Any] | None:
        """Advance ReplayClock by exactly one candle and run the shared TradingPipeline."""
        if self.cursor >= len(self.filtered_candles):
            self.state = ReplayState.COMPLETED
            return None

        candle = self.filtered_candles[self.cursor]
        self.cursor += 1
        self.clock.advance_to(candle.timestamp)
        self._processed_candles.append(candle)

        # Strictly point-in-time option chain <= clock.now()
        snaps = self.data_provider.get_option_chain(self.underlying, as_of=candle.timestamp)

        out = self.pipeline.process_closed_candle(
            candle=candle,
            history=list(self._processed_candles),
            option_snapshots=snaps,
            only_strategy=self.only_strategy,
            allow_live_llm=False,
        )
        ind = out.get("indicators") or {}
        realized = self.position_manager.total_realized_pnl()
        unrealized = self.position_manager.total_unrealized_pnl()
        total_pnl = round(realized + unrealized, 2)

        self._chart_points.append(
            {
                "timestamp": candle.timestamp.isoformat(),
                "time_label": candle.timestamp.strftime("%H:%M"),
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
                "ema_9": ind.get("ema_9"),
                "ema_21": ind.get("ema_21"),
                "vwap": ind.get("vwap"),
                "rsi_14": ind.get("rsi_14"),
                "regime": ind.get("regime"),
            }
        )
        self._pnl_curve.append(
            {
                "timestamp": candle.timestamp.isoformat(),
                "time_label": candle.timestamp.strftime("%H:%M"),
                "realized_pnl": realized,
                "unrealized_pnl": unrealized,
                "total_pnl": total_pnl,
            }
        )

        if self.cursor >= len(self.filtered_candles):
            self.state = ReplayState.COMPLETED
        elif self.state == ReplayState.IDLE:
            self.state = ReplayState.PAUSED
        return out

    def step_event(self) -> dict[str, Any] | None:
        return self.step_candle()

    def run_to_completion(self) -> dict[str, Any]:
        self.state = ReplayState.RUNNING
        while self.cursor < len(self.filtered_candles) and self.state == ReplayState.RUNNING:
            self.step_candle()
        if self.cursor >= len(self.filtered_candles):
            self.state = ReplayState.COMPLETED
        return self.get_snapshot()

    def run_comparison(self) -> dict[str, Any]:
        """Side-by-side comparison: Strategy-only vs Strategy + AI Research."""
        strat_only = HistoricalReplayEngine(
            settings=self.settings,
            config=self.config,
            underlying=self.underlying,
            trading_date=self.trading_date,
            interval=self.interval,
            candles=self.all_candles,
            option_snapshots=self.option_snapshots,
            instrument_master=self.instrument_master,
            speed=self.speed,
            start_time=self.start_time,
            end_time=self.end_time,
            use_ai_filter=False,
            initial_capital=self.initial_capital,
            only_strategy=self.only_strategy,
        )
        strat_only.run_to_completion()

        with_ai = HistoricalReplayEngine(
            settings=self.settings,
            config=self.config,
            underlying=self.underlying,
            trading_date=self.trading_date,
            interval=self.interval,
            candles=self.all_candles,
            option_snapshots=self.option_snapshots,
            instrument_master=self.instrument_master,
            speed=self.speed,
            start_time=self.start_time,
            end_time=self.end_time,
            use_ai_filter=True,
            initial_capital=self.initial_capital,
            only_strategy=self.only_strategy,
        )
        with_ai.run_to_completion()

        def _summarize(eng: HistoricalReplayEngine) -> dict[str, Any]:
            trades = eng.position_manager.all_trades()
            net = round(sum(t.net_pnl for t in trades), 2)
            wins = sum(1 for t in trades if t.net_pnl > 0)
            return {
                "trades": len(trades),
                "wins": wins,
                "win_rate": round((wins / len(trades)) * 100, 1) if trades else 0.0,
                "net_pnl": net,
                "signals": len(eng.pipeline.signals),
                "risk_rejections": sum(1 for r in eng.pipeline.risk_decisions if r.decision.value == "REJECTED"),
            }

        self.comparison_summary = {
            "strategy_only": _summarize(strat_only),
            "strategy_plus_ai": _summarize(with_ai),
            "underlying_move_points": round(
                (self.filtered_candles[-1].close - self.filtered_candles[0].open) if self.filtered_candles else 0.0,
                2,
            ),
        }
        return self.comparison_summary

    def get_snapshot(self) -> dict[str, Any]:
        trades = self.position_manager.all_trades()
        realized = self.position_manager.total_realized_pnl()
        unrealized = self.position_manager.total_unrealized_pnl()
        return {
            "session_id": self.session_id,
            "state": self.state.value,
            "underlying": self.underlying,
            "trading_date": self.trading_date,
            "interval": self.interval,
            "speed": self.speed,
            "use_ai_filter": self.use_ai_filter,
            "simulated_time": self.clock.now().isoformat(),
            "cursor": self.cursor,
            "total_candles": len(self.filtered_candles),
            "progress_pct": round((self.cursor / max(len(self.filtered_candles), 1)) * 100.0, 1),
            "summary": {
                "realized_pnl": realized,
                "unrealized_pnl": unrealized,
                "total_pnl": round(realized + unrealized, 2),
                "open_positions": len(self.position_manager.open_positions()),
                "trades_count": len(trades),
                "orders_count": len(self.pipeline.orders),
                "signals_count": len(self.pipeline.signals),
                "research_count": len(self.pipeline.research_history),
                "cash_available": round(self.broker.cash, 2),
            },
            "data_provenance": {
                "is_synthetic": any(c.provenance.value == "SYNTHETIC_SAMPLE" for c in self.filtered_candles),
                "facts_vs_estimates_note": (
                    "Candle OHLCV values represent market facts (or clearly tagged SYNTHETIC_SAMPLE). "
                    "Order fills, spread/slippage, transaction costs, and missing Greeks are SIMULATED/ESTIMATED."
                ),
            },
            "completeness_report": self.completeness_report.model_dump(mode="json"),
            "chart": self._chart_points,
            "pnl_curve": self._pnl_curve,
            "positions": [p.model_dump(mode="json") for p in self.position_manager.open_positions()],
            "orders": [o.model_dump(mode="json") for o in self.pipeline.orders[-100:]],
            "trades": [t.model_dump(mode="json") for t in trades],
            "signals": [s.model_dump(mode="json") for s in self.pipeline.signals[-100:]],
            "research_timeline": [r.model_dump(mode="json") for r in self.pipeline.research_history[-30:]],
            "risk_decisions": [r.model_dump(mode="json") for r in self.pipeline.risk_decisions[-100:]],
            "timeline_events": self.pipeline.timeline_events[-200:],
            "comparison": self.comparison_summary,
        }
