"""Unified TradingPipeline executed identically in HISTORICAL_REPLAY, LIVE_PAPER, and LIVE_AUTO."""

from __future__ import annotations

import uuid
from typing import Any

from trader.config import PlatformConfig
from trader.domain.clock import Clock
from trader.domain.enums import (
    MarketBias,
    OptionType,
    OrderSide,
    OrderStatus,
    OrderType,
    ProductType,
    RiskDecisionType,
    SignalAction,
)
from trader.domain.models import (
    Candle,
    IndicatorSnapshot,
    OptionSnapshot,
    OrderRecord,
    OrderRequest,
    Position,
    RiskDecision,
    StrategySignal,
    TradeRecord,
)
from trader.domain.protocols import DataProvider, ExecutionAdapter
from trader.execution.position_manager import PositionManager
from trader.indicators.engine import IndicatorEngine
from trader.options.selector import OptionsSelector
from trader.research.context_builder import ResearchContextBuilder
from trader.research.scheduler import ResearchScheduler
from trader.research.schemas import ResearchReport
from trader.research.tauric_adapter import TauricResearchAdapter
from trader.risk.engine import RiskEngine
from trader.strategies.registry import StrategyEngine


class TradingPipeline:
    """Single shared decision & execution pipeline — only providers/adapters differ by mode."""

    def __init__(
        self,
        clock: Clock,
        data_provider: DataProvider,
        execution_adapter: ExecutionAdapter,
        indicator_engine: IndicatorEngine,
        strategy_engine: StrategyEngine,
        options_selector: OptionsSelector,
        research_adapter: TauricResearchAdapter,
        research_scheduler: ResearchScheduler,
        context_builder: ResearchContextBuilder,
        risk_engine: RiskEngine,
        position_manager: PositionManager,
        config: PlatformConfig,
        underlying: str = "NIFTY",
        use_ai_filter: bool = True,
    ) -> None:
        self.clock = clock
        self.data_provider = data_provider
        self.execution = execution_adapter
        self.indicators = indicator_engine
        self.strategies = strategy_engine
        self.options_selector = options_selector
        self.research_adapter = research_adapter
        self.research_scheduler = research_scheduler
        self.context_builder = context_builder
        self.risk = risk_engine
        self.positions = position_manager
        self.config = config
        self.underlying = underlying
        self.use_ai_filter = use_ai_filter

        self.latest_indicators: IndicatorSnapshot | None = None
        self.latest_research: ResearchReport | None = None
        self.research_history: list[ResearchReport] = []
        self.signals: list[StrategySignal] = []
        self.risk_decisions: list[RiskDecision] = []
        self.orders: list[OrderRecord] = []
        self.timeline_events: list[dict[str, Any]] = []

    def reset_runtime(self) -> None:
        self.latest_indicators = None
        self.latest_research = None
        self.research_history.clear()
        self.signals.clear()
        self.risk_decisions.clear()
        self.orders.clear()
        self.timeline_events.clear()
        self.strategies.reset()
        self.research_scheduler.reset()
        self.positions.reset()

    def _make_order_ref(self, prefix: str = "GT") -> str:
        # Groww accepts 8-20 alphanumeric/hyphen chars
        return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"

    def process_closed_candle(
        self,
        candle: Candle,
        history: list[Candle],
        option_snapshots: list[OptionSnapshot],
        only_strategy: str | None = None,
        allow_live_llm: bool = False,
    ) -> dict[str, Any]:
        """Run one deterministic pipeline step on a newly closed candle."""
        now = candle.timestamp
        is_expiry_day = any(s.expiry_date == now.date() for s in option_snapshots)
        ind = self.indicators.compute_snapshot(history, is_expiry_day=is_expiry_day)
        step_out: dict[str, Any] = {
            "timestamp": now.isoformat(),
            "close": candle.close,
            "indicators": ind.model_dump(mode="json") if ind else None,
            "research_report": None,
            "signals": [],
            "risk_decisions": [],
            "orders": [],
            "closed_trades": [],
        }
        if ind is None:
            return step_out
        self.latest_indicators = ind

        # 1. Update open positions MTM & check SL/Target/EOD exits
        snap_map = {s.groww_symbol: s for s in option_snapshots}
        for pos in list(self.positions.open_positions()):
            opt = snap_map.get(pos.groww_symbol)
            if opt is None:
                continue
            c_high = opt.high if opt.high is not None else opt.ltp
            c_low = opt.low if opt.low is not None else opt.ltp
            c_close = opt.close if opt.close is not None else opt.ltp
            self.positions.update_mark_to_market(pos.groww_symbol, c_close, now)

            trigger = self.positions.check_sl_target_on_candle(
                pos.groww_symbol,
                candle_high=c_high,
                candle_low=c_low,
                candle_close=c_close,
                timestamp=now,
                force_eod_time=self.config.app.square_off_time,
            )
            if trigger is not None:
                exit_reason, ref_price, ambiguous, assumption = trigger
                exit_order = self._submit_exit_order(
                    pos=pos,
                    market_price=ref_price,
                    now=now,
                    exit_reason=exit_reason,
                    ambiguous=ambiguous,
                    assumption=assumption,
                )
                if exit_order is not None:
                    step_out["orders"].append(exit_order.model_dump(mode="json"))
                    if exit_order.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
                        trade = self.positions.close_position(
                            groww_symbol=pos.groww_symbol,
                            exit_price=exit_order.average_fill_price or ref_price,
                            exit_time=now,
                            exit_costs=exit_order.costs.total,
                            exit_reason=exit_reason,
                            is_simulated=exit_order.is_simulated,
                            market_regime=ind.regime.value,
                            ai_bias=self.latest_research.market_bias.value if self.latest_research else None,
                            ai_confidence=self.latest_research.confidence if self.latest_research else None,
                            ambiguous_intrabar=ambiguous,
                            fill_assumption=assumption,
                        )
                        if trade:
                            self.risk.record_trade_result(trade.net_pnl, now.strftime("%Y-%m-%d"))
                            step_out["closed_trades"].append(trade.model_dump(mode="json"))
                            self.timeline_events.append(
                                {
                                    "timestamp": now.isoformat(),
                                    "type": "EXIT",
                                    "symbol": trade.trading_symbol,
                                    "price": trade.exit_price,
                                    "pnl": trade.net_pnl,
                                    "reason": exit_reason,
                                }
                            )

        # 2. Scheduled AI Research (never invoked on every tick)
        if self.research_scheduler.should_run(now, ind.regime):
            ctx = self.context_builder.build(
                timestamp=now,
                underlying=self.underlying,
                indicators=ind,
                option_snapshots=option_snapshots,
            )
            report = self.research_adapter.run_research(ctx, allow_live_llm=allow_live_llm)
            self.research_scheduler.mark_executed(now, ind.regime)
            self.latest_research = report
            self.research_history.append(report)
            step_out["research_report"] = report.model_dump(mode="json")
            self.timeline_events.append(
                {
                    "timestamp": now.isoformat(),
                    "type": "RESEARCH",
                    "bias": report.market_bias.value,
                    "confidence": report.confidence,
                    "summary": report.summary,
                }
            )

        # 3. Quantitative Strategy Evaluation
        research_ctx = self.latest_research.model_dump(mode="json") if self.latest_research else None
        emitted_signals = self.strategies.evaluate_all(
            history, ind, self.underlying, research_context=research_ctx, only_strategy=only_strategy
        )

        for signal in emitted_signals:
            self.signals.append(signal)
            step_out["signals"].append(signal.model_dump(mode="json"))
            self.timeline_events.append(
                {
                    "timestamp": now.isoformat(),
                    "type": "SIGNAL",
                    "strategy": signal.strategy_name,
                    "action": signal.action.value,
                    "reason": signal.reason,
                }
            )

            if signal.action not in (SignalAction.BUY_CE, SignalAction.BUY_PE):
                continue

            # Informational AI alignment gate (never overrides RiskEngine)
            if self.use_ai_filter and self.latest_research is not None:
                bias = self.latest_research.market_bias
                conf = self.latest_research.confidence
                if (
                    signal.action == SignalAction.BUY_CE
                    and bias == MarketBias.BEARISH
                    and conf >= 0.65
                ) or (
                    signal.action == SignalAction.BUY_PE
                    and bias == MarketBias.BULLISH
                    and conf >= 0.65
                ):
                    self.timeline_events.append(
                        {
                            "timestamp": now.isoformat(),
                            "type": "AI_CONFLICT_SKIP",
                            "strategy": signal.strategy_name,
                            "action": signal.action.value,
                            "reason": f"Skipped due to opposing AI research bias {bias.value} ({conf:.2f}).",
                        }
                    )
                    continue

            # 4. Options Contract Selection
            opt_type = OptionType.CE if signal.action == SignalAction.BUY_CE else OptionType.PE
            inst_map = {}
            for s in option_snapshots:
                inst = self.data_provider.get_instrument(s.groww_symbol)
                if inst is not None:
                    inst_map[s.groww_symbol] = inst

            selected, sel_rejections = self.options_selector.select_contract(
                snapshots=option_snapshots,
                instruments=inst_map,
                spot_price=candle.close,
                option_type=opt_type,
                decision_time=now,
                is_replay=self.clock.is_simulated,
            )
            if selected is None:
                self.timeline_events.append(
                    {
                        "timestamp": now.isoformat(),
                        "type": "OPTION_REJECTED",
                        "strategy": signal.strategy_name,
                        "reason": "; ".join(sel_rejections[:2]),
                    }
                )
                continue

            opt_snap = selected.snapshot
            inst = selected.instrument
            est_delta = abs(opt_snap.greeks.delta) if opt_snap.greeks and opt_snap.greeks.delta else 0.5
            opt_sl = max(0.5, round(opt_snap.ltp - signal.stop_loss_points * est_delta, 2))
            opt_tgt = round(opt_snap.ltp + signal.target_points * est_delta, 2)

            margin = self.execution.get_margin()
            qty = self.risk.compute_position_size(
                capital=margin.net_available,
                entry_price=opt_snap.ltp,
                stop_loss_price=opt_sl,
                lot_size=inst.lot_size,
            )
            if qty <= 0:
                qty = inst.lot_size  # let RiskEngine record exact rejection reason deterministically

            order_req = OrderRequest(
                order_reference_id=self._make_order_ref("GT"),
                strategy_name=signal.strategy_name,
                signal_id=signal.signal_id,
                timestamp=now,
                exchange=inst.exchange,
                segment=inst.segment,
                trading_symbol=inst.trading_symbol,
                groww_symbol=inst.groww_symbol,
                exchange_token=inst.exchange_token,
                side=OrderSide.BUY,
                order_type=OrderType.LIMIT,
                product=ProductType.MIS,
                quantity=qty,
                lot_size=inst.lot_size,
                price=round(opt_snap.ltp * 1.005, 2),
                stop_loss_price=opt_sl,
                target_price=opt_tgt,
                estimated_slippage_bps=self.config.replay.default_slippage_bps,
                spread_pct=opt_snap.spread_pct,
                last_data_timestamp=opt_snap.timestamp,
                metadata={
                    "moneyness": selected.moneyness_label,
                    "selection_reason": selected.selection_reason,
                    "warnings": selected.warnings,
                },
            )

            # 5. Deterministic Risk Engine Validation (Final Authority)
            decision = self.risk.evaluate(
                request=order_req,
                open_positions=self.positions.open_positions(),
                margin=margin,
                daily_pnl=self.positions.total_realized_pnl(),
                is_replay=self.clock.is_simulated,
            )
            self.risk_decisions.append(decision)
            step_out["risk_decisions"].append(decision.model_dump(mode="json"))
            self.timeline_events.append(
                {
                    "timestamp": now.isoformat(),
                    "type": "RISK_" + decision.decision.value,
                    "order_ref": order_req.order_reference_id,
                    "symbol": inst.trading_symbol,
                    "reasons": decision.reasons,
                }
            )
            if decision.decision != RiskDecisionType.APPROVED:
                continue

            # 6. Order Execution
            order = self.execution.submit_order(
                request=order_req,
                market_price=opt_snap.ltp,
                bid=opt_snap.bid,
                ask=opt_snap.ask,
            )
            self.orders.append(order)
            step_out["orders"].append(order.model_dump(mode="json"))
            if order.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
                self.risk.record_entry_executed(now.strftime("%Y-%m-%d"))
                pos = Position(
                    position_id=f"pos-{uuid.uuid4().hex[:10]}",
                    strategy_name=signal.strategy_name,
                    trading_symbol=inst.trading_symbol,
                    groww_symbol=inst.groww_symbol,
                    exchange_token=inst.exchange_token,
                    segment=inst.segment,
                    option_type=opt_type,
                    strike_price=opt_snap.strike_price,
                    expiry_date=opt_snap.expiry_date,
                    lot_size=inst.lot_size,
                    quantity=order.filled_quantity,
                    average_entry_price=order.average_fill_price or opt_snap.ltp,
                    current_price=order.average_fill_price or opt_snap.ltp,
                    stop_loss_price=opt_sl,
                    target_price=opt_tgt,
                    entry_costs=order.costs.total,
                    opened_at=now,
                    updated_at=now,
                    is_open=True,
                    entry_order_ref=order.order_reference_id,
                    signal_id=signal.signal_id,
                    entry_reason=signal.reason,
                    ai_bias_at_entry=self.latest_research.market_bias.value if self.latest_research else None,
                )
                self.positions.register_open(pos)
                self.timeline_events.append(
                    {
                        "timestamp": now.isoformat(),
                        "type": "ENTRY",
                        "symbol": inst.trading_symbol,
                        "price": pos.average_entry_price,
                        "qty": pos.quantity,
                        "sl": opt_sl,
                        "target": opt_tgt,
                    }
                )

        return step_out

    def _submit_exit_order(
        self,
        pos: Position,
        market_price: float,
        now: Any,
        exit_reason: str,
        ambiguous: bool = False,
        assumption: str | None = None,
    ) -> OrderRecord | None:
        req = OrderRequest(
            order_reference_id=self._make_order_ref("EX"),
            strategy_name=pos.strategy_name,
            signal_id=pos.signal_id,
            timestamp=now,
            trading_symbol=pos.trading_symbol,
            groww_symbol=pos.groww_symbol,
            exchange_token=pos.exchange_token,
            segment=pos.segment,
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            product=ProductType.MIS,
            quantity=pos.quantity,
            lot_size=pos.lot_size,
            price=market_price,
            is_exit=True,
            estimated_slippage_bps=self.config.replay.default_slippage_bps,
            metadata={
                "exit_reason": exit_reason,
                "ambiguous_intrabar": ambiguous,
                "fill_assumption": assumption,
            },
        )
        decision = self.risk.evaluate(
            request=req,
            open_positions=self.positions.open_positions(),
            margin=self.execution.get_margin(),
            is_replay=self.clock.is_simulated,
        )
        self.risk_decisions.append(decision)
        if decision.decision != RiskDecisionType.APPROVED:
            return None
        order = self.execution.submit_order(request=req, market_price=market_price)
        self.orders.append(order)
        return order

    def emergency_square_off_all(self, reason: str = "KILL_SWITCH") -> list[TradeRecord]:
        """Square off every open position immediately via Risk-approved exit orders."""
        now = self.clock.now()
        closed: list[TradeRecord] = []
        for pos in list(self.positions.open_positions()):
            ltp = self.data_provider.get_latest_price(pos.groww_symbol, as_of=now) or pos.current_price
            order = self._submit_exit_order(
                pos=pos,
                market_price=ltp,
                now=now,
                exit_reason=reason,
                ambiguous=False,
                assumption="emergency_square_off",
            )
            if order and order.status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
                trade = self.positions.close_position(
                    groww_symbol=pos.groww_symbol,
                    exit_price=order.average_fill_price or ltp,
                    exit_time=now,
                    exit_costs=order.costs.total,
                    exit_reason=reason,
                    is_simulated=order.is_simulated,
                )
                if trade:
                    closed.append(trade)
        return closed
