"""Application state container managing modes, replay, backtesting, risk, and execution."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from trader.api.ws import ConnectionManager
from trader.backtesting.engine import BacktestingEngine
from trader.config import PlatformConfig, Settings, get_platform_config, get_settings
from trader.domain.clock import SystemClock
from trader.domain.enums import KillSwitchPolicy, TradingMode
from trader.execution.groww_execution_adapter import GrowwExecutionAdapter
from trader.execution.position_manager import PositionManager
from trader.execution.simulated_broker import SimulatedBroker
from trader.market_data.groww_auth import GrowwAuthManager
from trader.market_data.groww_client import GrowwClientWrapper
from trader.market_data.instrument_master import InstrumentMaster
from trader.monitoring.alerts import AlertManager
from trader.monitoring.health import build_health_report
from trader.persistence.db import DatabaseManager
from trader.persistence.redis_store import RedisStore
from trader.persistence.repositories import TradingRepository
from trader.replay.engine import HistoricalReplayEngine
from trader.replay.historical_session import ReplayDataError, load_historical_replay_session
from trader.replay.sample_data import generate_multi_day_dataset, generate_synthetic_session
from trader.research.tauric_adapter import TauricResearchAdapter
from trader.risk.engine import RiskEngine
from trader.risk.kill_switch import KillSwitch
from trader.risk.reconciler import BrokerReconciler
from trader.strategies.registry import StrategyEngine, build_strategies


class AppState:
    def __init__(
        self,
        settings: Settings | None = None,
        config: PlatformConfig | None = None,
    ) -> None:
        self.lock = threading.RLock()
        self.settings = settings or get_settings()
        self.config = config or get_platform_config()
        self.mode: TradingMode = self.settings.trading_mode
        # Safety invariant: LIVE_AUTO is NEVER enabled automatically on boot
        self.live_auto_active: bool = False
        self.live_activation_info: dict[str, Any] = {}

        # Persistence
        self.db = DatabaseManager(self.settings.database_url)
        self.db.create_all()
        self.repo = TradingRepository(self.db)
        self.redis = RedisStore(self.settings.redis_url, enabled=self.settings.redis_enabled)
        self.alerts = AlertManager(self.settings.alert_webhook_url)
        self.ws_manager = ConnectionManager()

        # Core shared services
        self.system_clock = SystemClock()
        self.kill_switch = KillSwitch(KillSwitchPolicy(self.config.risk.kill_switch_policy))
        self.risk_engine = RiskEngine(self.config.risk, self.kill_switch)
        self.reconciler = BrokerReconciler(self.risk_engine)
        self.instrument_master = InstrumentMaster(self.settings.data_cache_dir)
        self.strategy_engine = StrategyEngine(build_strategies(self.config.strategies))
        self.research_adapter = TauricResearchAdapter(self.settings, self.config.research)

        # Broker / Groww
        self.groww_auth = GrowwAuthManager(self.settings)
        self.groww_client = GrowwClientWrapper(self.settings, self.groww_auth)
        self.paper_broker = SimulatedBroker(
            clock=self.system_clock,
            initial_capital=self.config.replay.initial_capital,
            slippage_bps=self.config.replay.default_slippage_bps,
            spread_bps=self.config.replay.default_spread_bps,
            charges=self.config.charges,
        )
        self.paper_positions = PositionManager()
        self.live_adapter = GrowwExecutionAdapter(
            clock=self.system_clock,
            client=self.groww_client,
            live_auto_enabled_fn=lambda: self.live_auto_active and self.settings.enable_live_auto,
        )

        # Replay & Backtest Engines
        self.backtest_engine = BacktestingEngine(self.settings, self.config)
        self.replay_engine: HistoricalReplayEngine = self._create_default_replay()
        self.last_backtest: dict[str, Any] | None = None
        self.repo.log_system_event("INFO", "app", "STARTUP", f"Started in {self.mode.value} mode")

    def _create_default_replay(self) -> HistoricalReplayEngine:
        candles, snaps, master = generate_synthetic_session(
            trading_date="2025-11-20",
            underlying=self.config.app.underlying,
            interval=self.config.app.candle_interval,
        )
        self.instrument_master.register_many(master.all_instruments())
        return HistoricalReplayEngine(
            settings=self.settings,
            config=self.config,
            underlying=self.config.app.underlying,
            trading_date="2025-11-20",
            interval=self.config.app.candle_interval,
            candles=candles,
            option_snapshots=snaps,
            instrument_master=master,
            speed=self.config.replay.default_speed,
        )

    def create_replay_session(
        self,
        trading_date: str,
        underlying: str = "NIFTY",
        interval: str = "5minute",
        speed: int = 10,
        start_time: str = "09:15",
        end_time: str = "15:30",
        use_ai_filter: bool = True,
        scenario: str = "trend_and_reversal",
        only_strategy: str | None = None,
        data_source: str = "auto",
    ) -> HistoricalReplayEngine:
        source = (data_source or "auto").strip().lower()
        if source not in {"auto", "historical", "synthetic"}:
            raise ReplayDataError("data_source must be auto, historical, or synthetic.", status_code=400)

        use_historical = source == "historical" or (
            source == "auto" and self.settings.has_groww_credentials()
        )
        if use_historical:
            candles, snaps, master = load_historical_replay_session(
                settings=self.settings,
                client=self.groww_client,
                instrument_master=self.instrument_master,
                cache_dir=self.settings.data_cache_dir,
                trading_date=trading_date,
                underlying=underlying,
                interval=interval,
                start_time=start_time,
                end_time=end_time,
                repository=self.repo,
            )
        else:
            candles, snaps, master = generate_synthetic_session(
                trading_date=trading_date,
                underlying=underlying,
                interval=interval,
                scenario=scenario,
            )
        self.instrument_master.register_many(master.all_instruments())
        eng = HistoricalReplayEngine(
            settings=self.settings,
            config=self.config,
            underlying=underlying,
            trading_date=trading_date,
            interval=interval,
            candles=candles,
            option_snapshots=snaps,
            instrument_master=master,
            speed=speed,
            start_time=start_time,
            end_time=end_time,
            use_ai_filter=use_ai_filter,
            only_strategy=only_strategy,
        )
        self.replay_engine = eng
        snap = eng.get_snapshot()
        self.repo.save_replay_session(
            session_id=eng.session_id,
            trading_date=trading_date,
            underlying=underlying,
            interval=interval,
            speed=speed,
            status=eng.state.value,
            config={
                "start_time": start_time,
                "end_time": end_time,
                "use_ai_filter": use_ai_filter,
                "scenario": scenario,
                "data_source": "historical" if use_historical else "synthetic",
            },
            completeness_report=snap["completeness_report"],
            summary=snap["summary"],
        )
        return eng

    def run_backtest(
        self,
        strategy_name: str,
        num_days: int = 12,
        interval: str = "5minute",
        slippage_bps: float | None = None,
        use_ai_filter: bool = False,
    ) -> dict[str, Any]:
        candles, snaps, master = generate_multi_day_dataset(num_days=num_days, interval=interval)
        res = self.backtest_engine.run(
            strategy_name=strategy_name,
            candles=candles,
            option_snapshots=snaps,
            instrument_master=master,
            interval=interval,
            slippage_bps=slippage_bps,
            use_ai_filter=use_ai_filter,
        )
        self.last_backtest = res
        self.repo.save_backtest_result(
            run_id=res["run_id"],
            strategy_name=strategy_name,
            interval=interval,
            start_date=res["start_date"],
            end_date=res["end_date"],
            metrics=res["metrics"],
            config={"num_days": num_days, "slippage_bps": slippage_bps, "use_ai_filter": use_ai_filter},
        )
        return res

    def switch_mode(self, new_mode: TradingMode, actor: str) -> dict[str, Any]:
        if new_mode == TradingMode.LIVE_AUTO and not (self.settings.enable_live_auto and self.live_auto_active):
            raise PermissionError(
                "LIVE_AUTO is gated. Enable ENABLE_LIVE_AUTO=true and complete explicit activation checks first."
            )
        prev = self.mode
        self.mode = new_mode
        self.repo.append_audit_log(
            actor=actor,
            action="MODE_SWITCH",
            resource_type="system",
            resource_id="trading_mode",
            mode=new_mode.value,
            details={"from": prev.value, "to": new_mode.value},
        )
        return {"previous_mode": prev.value, "current_mode": new_mode.value}

    def activate_live_auto(
        self,
        actor: str,
        confirmed_risk_limits: bool,
        confirmed_static_ip: bool,
        confirmed_compliance: bool,
        confirmed_broker_auth: bool,
    ) -> dict[str, Any]:
        if not self.settings.enable_live_auto:
            raise PermissionError("Server flag ENABLE_LIVE_AUTO is false. Refusing live activation.")
        if not all([confirmed_risk_limits, confirmed_static_ip, confirmed_compliance, confirmed_broker_auth]):
            raise ValueError("All four compliance and authorization confirmations are required.")
        if self.kill_switch.is_active:
            raise ValueError("Cannot activate LIVE_AUTO while emergency kill switch is active.")
        if not self.settings.has_groww_credentials():
            raise ValueError("Groww API credentials are not configured.")

        self.live_auto_active = True
        self.mode = TradingMode.LIVE_AUTO
        self.live_activation_info = {
            "activated_by": actor,
            "activated_at": datetime.now(timezone.utc).isoformat(),
            "confirmed_risk_limits": confirmed_risk_limits,
            "confirmed_static_ip": confirmed_static_ip,
            "confirmed_compliance": confirmed_compliance,
            "confirmed_broker_auth": confirmed_broker_auth,
        }
        self.repo.append_audit_log(
            actor=actor,
            action="LIVE_AUTO_ACTIVATED",
            resource_type="trading_mode",
            resource_id="LIVE_AUTO",
            mode=TradingMode.LIVE_AUTO.value,
            details=self.live_activation_info,
        )
        return {"status": "LIVE_AUTO_ACTIVE", **self.live_activation_info}

    def deactivate_live_auto(self, actor: str, reason: str = "operator_disabled") -> dict[str, Any]:
        self.live_auto_active = False
        if self.mode == TradingMode.LIVE_AUTO:
            self.mode = TradingMode.HISTORICAL_REPLAY
        self.repo.append_audit_log(
            actor=actor,
            action="LIVE_AUTO_DEACTIVATED",
            resource_type="trading_mode",
            resource_id="LIVE_AUTO",
            mode=self.mode.value,
            details={"reason": reason},
        )
        return {"status": "LIVE_AUTO_DISABLED", "mode": self.mode.value}

    def health(self) -> dict[str, Any]:
        return build_health_report(
            db_ok=self.db.ping(),
            redis_connected=self.redis.is_connected,
            redis_enabled=self.settings.redis_enabled,
            mode=self.mode.value,
            live_auto_enabled=self.live_auto_active and self.settings.enable_live_auto,
            kill_switch_active=self.kill_switch.is_active,
            reconciliation_ok=self.risk_engine.reconciliation_ok,
            broker_status={
                "groww_auth": self.groww_auth.status(),
                "paper_broker": self.paper_broker.get_broker_health(),
            },
            research_status=self.research_adapter.status(),
            replay_status={
                "session_id": self.replay_engine.session_id,
                "state": self.replay_engine.state.value,
                "progress_pct": self.replay_engine.get_snapshot()["progress_pct"],
            },
        )
