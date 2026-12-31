"""FastAPI main application wiring all routers, CORS, auth, and WebSockets."""

from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from trader.api.auth import authenticate_user, create_access_token, get_current_user
from trader.api.state import AppState
from trader.backtesting.validation import run_cost_sensitivity, run_walk_forward_validation
from trader.config import Settings, get_settings
from trader.domain.enums import KillSwitchPolicy, TradingMode
from trader.logging_setup import configure_logging
from trader.replay.historical_session import ReplayDataError
from trader.replay.sample_data import generate_multi_day_dataset


class LoginRequest(BaseModel):
    username: str
    password: str


class ModeSwitchRequest(BaseModel):
    mode: TradingMode


class KillSwitchRequest(BaseModel):
    reason: str = "Operator triggered emergency kill switch"
    policy: KillSwitchPolicy | None = None


class ReplayCreateRequest(BaseModel):
    trading_date: str = "2025-11-20"
    underlying: str = "NIFTY"
    interval: str = "5minute"
    speed: int = 10
    start_time: str = "09:15"
    end_time: str = "15:30"
    use_ai_filter: bool = True
    scenario: str = "trend_and_reversal"
    only_strategy: str | None = None
    data_source: str = "auto"


class ReplaySpeedRequest(BaseModel):
    speed: int = Field(gt=0, le=100)


class BacktestRequest(BaseModel):
    strategy_name: str = "trend_following"
    num_days: int = Field(default=12, ge=2, le=60)
    interval: str = "5minute"
    slippage_bps: float | None = None
    use_ai_filter: bool = False


class StrategyUpdateRequest(BaseModel):
    enabled: bool | None = None
    params: dict | None = None


class RiskUpdateRequest(BaseModel):
    max_risk_per_trade_inr: float | None = None
    max_daily_loss_inr: float | None = None
    max_daily_trades: int | None = None
    max_concurrent_positions: int | None = None
    max_exposure_inr: float | None = None
    max_lots_per_order: int | None = None


class LiveActivateRequest(BaseModel):
    confirmed_risk_limits: bool = False
    confirmed_static_ip: bool = False
    confirmed_compliance: bool = False
    confirmed_broker_auth: bool = False


def create_app(app_state: AppState | None = None) -> FastAPI:
    settings = app_state.settings if app_state else get_settings()
    configure_logging(settings.log_level, settings.log_dir)
    state = app_state or AppState(settings=settings)

    app = FastAPI(
        title="Grow AI Trader API",
        version="0.1.0",
        description="Automated NIFTY F&O trading platform (Groww + Tauric Research + Historical Replay).",
    )
    app.state.trading = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix="/api/v1")

    # ---- Auth & Health ----
    @api.post("/auth/login")
    def login(body: LoginRequest, s: Settings = Depends(get_settings)) -> dict:
        user = authenticate_user(body.username, body.password, state.settings)
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        token = create_access_token(user["username"], user["role"], state.settings)
        state.repo.append_audit_log(actor=user["username"], action="LOGIN", mode=state.mode.value)
        return {"access_token": token, "token_type": "bearer", "user": user}

    @api.get("/health")
    def health() -> dict:
        return state.health()

    @api.get("/overview")
    def overview(user: dict = Depends(get_current_user)) -> dict:
        rep = state.replay_engine.get_snapshot()
        return {
            "mode": state.mode.value,
            "live_auto_gate_env": state.settings.enable_live_auto,
            "live_auto_active": state.live_auto_active,
            "kill_switch": state.kill_switch.status(),
            "reconciliation_ok": state.risk_engine.reconciliation_ok,
            "replay_summary": rep["summary"],
            "replay_state": rep["state"],
            "simulated_time": rep["simulated_time"],
            "strategies": state.strategy_engine.list_strategies(),
            "research_status": state.research_adapter.status(),
            "latest_research": rep["research_timeline"][-1] if rep["research_timeline"] else None,
            "last_backtest": {
                "run_id": state.last_backtest["run_id"],
                "strategy_name": state.last_backtest["strategy_name"],
                "net_pnl": state.last_backtest["metrics"]["net_pnl"],
                "win_rate": state.last_backtest["metrics"]["win_rate"],
                "sharpe_ratio": state.last_backtest["metrics"]["sharpe_ratio"],
            }
            if state.last_backtest
            else None,
            "health": state.health(),
        }

    # ---- Mode & Live Gate ----
    @api.post("/system/mode")
    def switch_mode(body: ModeSwitchRequest, user: dict = Depends(get_current_user)) -> dict:
        try:
            return state.switch_mode(body.mode, actor=user["sub"])
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))

    @api.post("/trading/live/activate")
    def activate_live(body: LiveActivateRequest, user: dict = Depends(get_current_user)) -> dict:
        try:
            return state.activate_live_auto(
                actor=user["sub"],
                confirmed_risk_limits=body.confirmed_risk_limits,
                confirmed_static_ip=body.confirmed_static_ip,
                confirmed_compliance=body.confirmed_compliance,
                confirmed_broker_auth=body.confirmed_broker_auth,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    @api.post("/trading/live/deactivate")
    def deactivate_live(user: dict = Depends(get_current_user)) -> dict:
        return state.deactivate_live_auto(actor=user["sub"])

    # ---- Market & Option Chain ----
    @api.get("/market/snapshot")
    def market_snapshot(user: dict = Depends(get_current_user)) -> dict:
        rep = state.replay_engine.get_snapshot()
        latest = rep["chart"][-1] if rep["chart"] else None
        return {
            "underlying": state.replay_engine.underlying,
            "mode": state.mode.value,
            "simulated_time": rep["simulated_time"],
            "latest_candle": latest,
            "candles": rep["chart"][-120:],
            "provenance": rep["data_provenance"],
        }

    @api.get("/market/option-chain")
    def option_chain(user: dict = Depends(get_current_user)) -> dict:
        eng = state.replay_engine
        snaps = eng.data_provider.get_option_chain(eng.underlying, as_of=eng.clock.now())
        return {
            "underlying": eng.underlying,
            "as_of": eng.clock.now().isoformat(),
            "is_simulated_time": eng.clock.is_simulated,
            "count": len(snaps),
            "expiries": [e.isoformat() for e in eng.data_provider.get_available_expiries(eng.underlying)],
            "contracts": [s.model_dump(mode="json") for s in snaps],
        }

    # ---- Strategies ----
    @api.get("/strategies")
    def list_strategies(user: dict = Depends(get_current_user)) -> dict:
        return {"strategies": state.strategy_engine.list_strategies()}

    @api.patch("/strategies/{name}")
    def update_strategy(
        name: str, body: StrategyUpdateRequest, user: dict = Depends(get_current_user)
    ) -> dict:
        updates = dict(body.params or {})
        if body.enabled is not None:
            updates["enabled"] = body.enabled
        ok = state.strategy_engine.update_params(name, updates)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Strategy {name} not found")
        # Sync into config for new replay/backtest runs
        if name in state.config.strategies:
            state.config.strategies[name].update(updates)
        state.repo.append_audit_log(
            actor=user["sub"],
            action="STRATEGY_UPDATED",
            resource_type="strategy",
            resource_id=name,
            mode=state.mode.value,
            details=updates,
        )
        return {"strategy": name, "updated": updates}

    # ---- AI Research ----
    @api.get("/research/reports")
    def research_reports(user: dict = Depends(get_current_user)) -> dict:
        return {
            "status": state.research_adapter.status(),
            "reports": [r.model_dump(mode="json") for r in state.replay_engine.pipeline.research_history[-50:]],
        }

    # ---- Historical Replay ----
    @api.get("/replay/state")
    def replay_state(user: dict = Depends(get_current_user)) -> dict:
        return state.replay_engine.get_snapshot()

    @api.post("/replay/session")
    def replay_create(body: ReplayCreateRequest, user: dict = Depends(get_current_user)) -> dict:
        try:
            eng = state.create_replay_session(
                trading_date=body.trading_date,
                underlying=body.underlying,
                interval=body.interval,
                speed=body.speed,
                start_time=body.start_time,
                end_time=body.end_time,
                use_ai_filter=body.use_ai_filter,
                scenario=body.scenario,
                only_strategy=body.only_strategy,
                data_source=body.data_source,
            )
        except ReplayDataError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        state.repo.append_audit_log(
            actor=user["sub"],
            action="REPLAY_CREATED",
            resource_type="replay_session",
            resource_id=eng.session_id,
            mode=state.mode.value,
            details=body.model_dump(),
        )
        return eng.get_snapshot()

    @api.post("/replay/step")
    def replay_step(user: dict = Depends(get_current_user)) -> dict:
        state.replay_engine.step_candle()
        snap = state.replay_engine.get_snapshot()
        state.ws_manager.broadcast_sync({"type": "replay_update", "progress_pct": snap["progress_pct"]})
        return snap

    @api.post("/replay/run")
    def replay_run(user: dict = Depends(get_current_user)) -> dict:
        snap = state.replay_engine.run_to_completion()
        state.ws_manager.broadcast_sync({"type": "replay_completed", "session_id": snap["session_id"]})
        return snap

    @api.post("/replay/pause")
    def replay_pause(user: dict = Depends(get_current_user)) -> dict:
        state.replay_engine.pause()
        return state.replay_engine.get_snapshot()

    @api.post("/replay/resume")
    def replay_resume(user: dict = Depends(get_current_user)) -> dict:
        state.replay_engine.resume()
        return state.replay_engine.get_snapshot()

    @api.post("/replay/stop")
    def replay_stop(user: dict = Depends(get_current_user)) -> dict:
        state.replay_engine.stop()
        return state.replay_engine.get_snapshot()

    @api.post("/replay/restart")
    def replay_restart(user: dict = Depends(get_current_user)) -> dict:
        state.replay_engine.restart()
        return state.replay_engine.get_snapshot()

    @api.post("/replay/speed")
    def replay_speed(body: ReplaySpeedRequest, user: dict = Depends(get_current_user)) -> dict:
        try:
            state.replay_engine.set_speed(body.speed)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {"speed": state.replay_engine.speed}

    @api.post("/replay/compare")
    def replay_compare(user: dict = Depends(get_current_user)) -> dict:
        return state.replay_engine.run_comparison()

    # ---- Backtesting ----
    @api.post("/backtest/run")
    def backtest_run(body: BacktestRequest, user: dict = Depends(get_current_user)) -> dict:
        res = state.run_backtest(
            strategy_name=body.strategy_name,
            num_days=body.num_days,
            interval=body.interval,
            slippage_bps=body.slippage_bps,
            use_ai_filter=body.use_ai_filter,
        )
        return res

    @api.post("/backtest/validate")
    def backtest_validate(body: BacktestRequest, user: dict = Depends(get_current_user)) -> dict:
        candles, snaps, master = generate_multi_day_dataset(
            num_days=body.num_days, interval=body.interval
        )
        wf = run_walk_forward_validation(
            state.backtest_engine,
            body.strategy_name,
            candles,
            snaps,
            master,
            interval=body.interval,
        )
        cost_sens = run_cost_sensitivity(
            state.backtest_engine,
            body.strategy_name,
            candles,
            snaps,
            master,
            interval=body.interval,
        )
        return {"walk_forward": wf, "cost_sensitivity": cost_sens}

    @api.get("/backtest/history")
    def backtest_history(user: dict = Depends(get_current_user)) -> dict:
        return {"results": state.repo.list_backtests(limit=30)}

    # ---- Positions, Orders, Analytics ----
    @api.get("/trading/positions")
    def open_positions(user: dict = Depends(get_current_user)) -> dict:
        return {
            "mode": state.mode.value,
            "replay_positions": [p.model_dump(mode="json") for p in state.replay_engine.position_manager.open_positions()],
            "paper_positions": [p.model_dump(mode="json") for p in state.paper_broker.get_positions()],
            "margin": state.paper_broker.get_margin().model_dump(mode="json"),
        }

    @api.get("/trading/orders")
    def orders_list(user: dict = Depends(get_current_user)) -> dict:
        return {
            "replay_orders": [o.model_dump(mode="json") for o in state.replay_engine.pipeline.orders],
            "paper_orders": [o.model_dump(mode="json") for o in state.paper_broker.get_order_book()],
            "persisted_orders": state.repo.list_orders(limit=100),
        }

    @api.get("/analytics/performance")
    def performance_analytics(user: dict = Depends(get_current_user)) -> dict:
        from trader.backtesting.metrics import compute_performance_metrics

        trades = state.replay_engine.position_manager.all_trades()
        return {
            "replay_metrics": compute_performance_metrics(trades, state.replay_engine.initial_capital),
            "last_backtest": state.last_backtest,
        }

    # ---- Risk & Kill Switch ----
    @api.get("/risk/status")
    def risk_status(user: dict = Depends(get_current_user)) -> dict:
        return {
            **state.risk_engine.get_config_snapshot(),
            "recent_decisions": [r.model_dump(mode="json") for r in state.replay_engine.pipeline.risk_decisions[-50:]],
            "last_reconciliation": state.reconciler.last_result.to_dict() if state.reconciler.last_result else None,
        }

    @api.patch("/risk/limits")
    def update_risk_limits(body: RiskUpdateRequest, user: dict = Depends(get_current_user)) -> dict:
        updates = {k: v for k, v in body.model_dump().items() if v is not None}
        for k, v in updates.items():
            setattr(state.risk_engine.limits, k, v)
        state.repo.append_audit_log(
            actor=user["sub"],
            action="RISK_LIMITS_UPDATED",
            resource_type="risk",
            resource_id="limits",
            mode=state.mode.value,
            details=updates,
        )
        return {"limits": state.risk_engine.limits.model_dump()}

    @api.post("/risk/kill-switch/activate")
    def activate_kill_switch(body: KillSwitchRequest, user: dict = Depends(get_current_user)) -> dict:
        event = state.kill_switch.activate(actor=user["sub"], reason=body.reason, policy=body.policy)
        squared_off = []
        if state.kill_switch.policy == KillSwitchPolicy.SQUARE_OFF_ALL:
            closed = state.replay_engine.pipeline.emergency_square_off_all("KILL_SWITCH")
            squared_off = [t.model_dump(mode="json") for t in closed]
        state.repo.append_audit_log(
            actor=user["sub"],
            action="KILL_SWITCH_ACTIVATED",
            resource_type="risk",
            resource_id="kill_switch",
            mode=state.mode.value,
            details={"reason": body.reason, "policy": state.kill_switch.policy.value, "squared_off_count": len(squared_off)},
        )
        state.alerts.send("CRITICAL", "Kill Switch Activated", body.reason, event)
        return {"status": state.kill_switch.status(), "squared_off": squared_off}

    @api.post("/risk/kill-switch/reset")
    def reset_kill_switch(body: KillSwitchRequest, user: dict = Depends(get_current_user)) -> dict:
        event = state.kill_switch.reset(actor=user["sub"], reason=body.reason)
        state.repo.append_audit_log(
            actor=user["sub"],
            action="KILL_SWITCH_RESET",
            resource_type="risk",
            resource_id="kill_switch",
            mode=state.mode.value,
            details={"reason": body.reason},
        )
        return {"status": state.kill_switch.status(), "event": event}

    @api.post("/risk/reconcile")
    def trigger_reconcile(user: dict = Depends(get_current_user)) -> dict:
        res = state.reconciler.reconcile(state.paper_positions.open_positions(), state.paper_broker)
        return res.to_dict()

    # ---- Audit History ----
    @api.get("/audit/logs")
    def audit_logs(user: dict = Depends(get_current_user)) -> dict:
        return {"logs": state.repo.list_audit_logs(limit=200)}

    app.include_router(api)

    @app.websocket("/ws/stream")
    async def ws_stream(ws: WebSocket) -> None:
        await state.ws_manager.connect(ws)
        try:
            await ws.send_json({"type": "connected", "mode": state.mode.value})
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            state.ws_manager.disconnect(ws)

    return app


app = create_app()
