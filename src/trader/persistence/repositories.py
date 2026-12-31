"""Repository helpers for durable MySQL / SQLite persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select

from trader.domain.models import (
    Candle,
    OrderRecord,
    Position,
    RiskDecision,
    StrategySignal,
    TradeRecord,
)
from trader.persistence.db import DatabaseManager
from trader.persistence.models import (
    AuditLogRow,
    BacktestResultRow,
    HistoricalCandleRow,
    OrderEventRow,
    OrderRow,
    PositionRow,
    ReplaySessionRow,
    ResearchReportRow,
    RiskDecisionRow,
    StrategySignalRow,
    SystemEventRow,
    TradeRow,
)


class TradingRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def append_audit_log(
        self,
        actor: str,
        action: str,
        resource_type: str = "",
        resource_id: str = "",
        mode: str = "HISTORICAL_REPLAY",
        details: dict[str, Any] | None = None,
    ) -> None:
        with self.db.session() as sess:
            sess.add(
                AuditLogRow(
                    timestamp=datetime.now(timezone.utc),
                    actor=actor,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    mode=mode,
                    details=details or {},
                )
            )

    def log_system_event(
        self,
        level: str,
        component: str,
        event_type: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self.db.session() as sess:
            sess.add(
                SystemEventRow(
                    timestamp=datetime.now(timezone.utc),
                    level=level,
                    component=component,
                    event_type=event_type,
                    message=message,
                    details=details or {},
                )
            )

    def upsert_candles(self, candles: list[Candle]) -> int:
        if not candles:
            return 0
        inserted = 0
        with self.db.session() as sess:
            for c in candles:
                existing = sess.execute(
                    select(HistoricalCandleRow).where(
                        HistoricalCandleRow.groww_symbol == c.symbol,
                        HistoricalCandleRow.interval == c.interval,
                        HistoricalCandleRow.timestamp == c.timestamp,
                    )
                ).scalar_one_or_none()
                if existing is None:
                    sess.add(
                        HistoricalCandleRow(
                            groww_symbol=c.symbol,
                            exchange=c.exchange.value,
                            segment=c.segment.value,
                            interval=c.interval,
                            timestamp=c.timestamp,
                            open=c.open,
                            high=c.high,
                            low=c.low,
                            close=c.close,
                            volume=c.volume,
                            open_interest=c.open_interest,
                            provenance=c.provenance.value,
                        )
                    )
                    inserted += 1
        return inserted

    def save_signal(self, signal: StrategySignal, mode: str) -> None:
        with self.db.session() as sess:
            if sess.execute(
                select(StrategySignalRow).where(StrategySignalRow.signal_id == signal.signal_id)
            ).scalar_one_or_none():
                return
            sess.add(
                StrategySignalRow(
                    signal_id=signal.signal_id,
                    mode=mode,
                    strategy_name=signal.strategy_name,
                    strategy_version=signal.strategy_version,
                    timestamp=signal.timestamp,
                    underlying=signal.underlying,
                    action=signal.action.value,
                    confidence=signal.confidence,
                    entry_reference_price=signal.entry_reference_price,
                    stop_loss_points=signal.stop_loss_points,
                    target_points=signal.target_points,
                    regime=signal.regime.value,
                    reason=signal.reason,
                    payload=signal.model_dump(mode="json"),
                )
            )

    def save_risk_decision(self, decision: RiskDecision) -> None:
        with self.db.session() as sess:
            if sess.execute(
                select(RiskDecisionRow).where(RiskDecisionRow.decision_id == decision.decision_id)
            ).scalar_one_or_none():
                return
            sess.add(
                RiskDecisionRow(
                    decision_id=decision.decision_id,
                    order_reference_id=decision.order_reference_id,
                    timestamp=decision.timestamp,
                    decision=decision.decision.value,
                    approved_quantity=decision.approved_quantity,
                    reasons=decision.reasons,
                    checks=decision.checks,
                    snapshot=decision.snapshot,
                )
            )

    def save_order(self, order: OrderRecord, mode: str, prev_status: str | None = None) -> None:
        with self.db.session() as sess:
            row = sess.execute(
                select(OrderRow).where(OrderRow.order_reference_id == order.order_reference_id)
            ).scalar_one_or_none()
            if row is None:
                row = OrderRow(
                    order_reference_id=order.order_reference_id,
                    broker_order_id=order.broker_order_id,
                    mode=mode,
                    strategy_name=order.strategy_name,
                    signal_id=order.signal_id,
                    trading_symbol=order.trading_symbol,
                    groww_symbol=order.groww_symbol,
                    exchange=order.exchange.value,
                    segment=order.segment.value,
                    side=order.side.value,
                    order_type=order.order_type.value,
                    product=order.product.value,
                    quantity=order.quantity,
                    filled_quantity=order.filled_quantity,
                    requested_price=order.requested_price,
                    average_fill_price=order.average_fill_price,
                    status=order.status.value,
                    is_exit=order.is_exit,
                    is_simulated=order.is_simulated,
                    total_costs=order.costs.total,
                    rejection_reason=order.rejection_reason,
                    ambiguous_intrabar=order.ambiguous_intrabar,
                    fill_assumption=order.fill_assumption,
                    payload=order.model_dump(mode="json"),
                    created_at=order.created_at,
                    updated_at=order.updated_at,
                )
                sess.add(row)
            else:
                prev_status = row.status
                row.broker_order_id = order.broker_order_id
                row.filled_quantity = order.filled_quantity
                row.average_fill_price = order.average_fill_price
                row.status = order.status.value
                row.total_costs = order.costs.total
                row.rejection_reason = order.rejection_reason
                row.ambiguous_intrabar = order.ambiguous_intrabar
                row.fill_assumption = order.fill_assumption
                row.payload = order.model_dump(mode="json")
                row.updated_at = order.updated_at

            sess.add(
                OrderEventRow(
                    order_reference_id=order.order_reference_id,
                    from_status=prev_status,
                    to_status=order.status.value,
                    message=order.rejection_reason or "",
                    payload={"filled_quantity": order.filled_quantity, "avg_price": order.average_fill_price},
                    timestamp=order.updated_at,
                )
            )

    def save_position(self, pos: Position, mode: str) -> None:
        with self.db.session() as sess:
            row = sess.execute(
                select(PositionRow).where(PositionRow.position_id == pos.position_id)
            ).scalar_one_or_none()
            if row is None:
                sess.add(
                    PositionRow(
                        position_id=pos.position_id,
                        mode=mode,
                        strategy_name=pos.strategy_name,
                        trading_symbol=pos.trading_symbol,
                        groww_symbol=pos.groww_symbol,
                        quantity=pos.quantity,
                        lot_size=pos.lot_size,
                        average_entry_price=pos.average_entry_price,
                        current_price=pos.current_price,
                        stop_loss_price=pos.stop_loss_price,
                        target_price=pos.target_price,
                        unrealized_pnl=pos.unrealized_pnl,
                        realized_pnl=pos.realized_pnl,
                        is_open=pos.is_open,
                        opened_at=pos.opened_at,
                        updated_at=pos.updated_at,
                    )
                )
            else:
                row.current_price = pos.current_price
                row.unrealized_pnl = pos.unrealized_pnl
                row.realized_pnl = pos.realized_pnl
                row.is_open = pos.is_open
                row.updated_at = pos.updated_at

    def save_trade(self, trade: TradeRecord, mode: str) -> None:
        with self.db.session() as sess:
            if sess.execute(
                select(TradeRow).where(TradeRow.trade_id == trade.trade_id)
            ).scalar_one_or_none():
                return
            sess.add(
                TradeRow(
                    trade_id=trade.trade_id,
                    mode=mode,
                    strategy_name=trade.strategy_name,
                    signal_id=trade.signal_id,
                    trading_symbol=trade.trading_symbol,
                    groww_symbol=trade.groww_symbol,
                    option_type=trade.option_type,
                    strike_price=trade.strike_price,
                    expiry_date=trade.expiry_date,
                    quantity=trade.quantity,
                    entry_time=trade.entry_time,
                    exit_time=trade.exit_time,
                    entry_price=trade.entry_price,
                    exit_price=trade.exit_price,
                    gross_pnl=trade.gross_pnl,
                    total_costs=trade.total_costs,
                    net_pnl=trade.net_pnl,
                    exit_reason=trade.exit_reason,
                    market_regime=trade.market_regime,
                    ai_bias=trade.ai_bias,
                    is_simulated=trade.is_simulated,
                    ambiguous_intrabar=trade.ambiguous_intrabar,
                    holding_seconds=trade.holding_seconds,
                )
            )

    def save_research_report(self, report: dict[str, Any], mode: str) -> None:
        with self.db.session() as sess:
            if sess.execute(
                select(ResearchReportRow).where(ResearchReportRow.report_id == report["report_id"])
            ).scalar_one_or_none():
                return
            ts = report["timestamp"]
            if isinstance(ts, str):
                ts = datetime.fromisoformat(ts)
            sess.add(
                ResearchReportRow(
                    report_id=report["report_id"],
                    timestamp=ts,
                    underlying=report.get("underlying", "NIFTY"),
                    mode=mode,
                    provider=report.get("provider", "deterministic_fallback"),
                    market_bias=report.get("market_bias", "NEUTRAL"),
                    confidence=float(report.get("confidence", 0.0)),
                    market_regime=report.get("market_regime", "UNKNOWN"),
                    payload=report,
                )
            )

    def save_replay_session(
        self,
        session_id: str,
        trading_date: str,
        underlying: str,
        interval: str,
        speed: int,
        status: str,
        config: dict[str, Any],
        completeness_report: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        with self.db.session() as sess:
            row = sess.execute(
                select(ReplaySessionRow).where(ReplaySessionRow.session_id == session_id)
            ).scalar_one_or_none()
            if row is None:
                sess.add(
                    ReplaySessionRow(
                        session_id=session_id,
                        trading_date=trading_date,
                        underlying=underlying,
                        interval=interval,
                        speed=speed,
                        status=status,
                        config=config,
                        completeness_report=completeness_report,
                        summary=summary,
                    )
                )
            else:
                row.status = status
                row.speed = speed
                row.summary = summary
                row.completeness_report = completeness_report
                row.updated_at = datetime.now(timezone.utc)

    def save_backtest_result(
        self,
        run_id: str,
        strategy_name: str,
        interval: str,
        start_date: str,
        end_date: str,
        metrics: dict[str, Any],
        config: dict[str, Any],
    ) -> None:
        with self.db.session() as sess:
            sess.add(
                BacktestResultRow(
                    run_id=run_id,
                    strategy_name=strategy_name,
                    interval=interval,
                    start_date=start_date,
                    end_date=end_date,
                    net_pnl=float(metrics.get("net_pnl", 0.0)),
                    sharpe_ratio=float(metrics.get("sharpe_ratio", 0.0)),
                    max_drawdown=float(metrics.get("max_drawdown", 0.0)),
                    total_trades=int(metrics.get("total_trades", 0)),
                    win_rate=float(metrics.get("win_rate", 0.0)),
                    config=config,
                    metrics=metrics,
                )
            )

    def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(AuditLogRow).order_by(desc(AuditLogRow.id)).limit(limit)
            ).scalars().all()
            return [
                {
                    "id": r.id,
                    "timestamp": r.timestamp.isoformat(),
                    "actor": r.actor,
                    "action": r.action,
                    "resource_type": r.resource_type,
                    "resource_id": r.resource_id,
                    "mode": r.mode,
                    "details": r.details,
                }
                for r in rows
            ]

    def list_orders(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(OrderRow).order_by(desc(OrderRow.id)).limit(limit)
            ).scalars().all()
            return [r.payload for r in rows]

    def list_trades(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(TradeRow).order_by(desc(TradeRow.id)).limit(limit)
            ).scalars().all()
            return [
                {
                    "trade_id": r.trade_id,
                    "strategy_name": r.strategy_name,
                    "trading_symbol": r.trading_symbol,
                    "quantity": r.quantity,
                    "entry_time": r.entry_time.isoformat(),
                    "exit_time": r.exit_time.isoformat(),
                    "entry_price": r.entry_price,
                    "exit_price": r.exit_price,
                    "gross_pnl": r.gross_pnl,
                    "total_costs": r.total_costs,
                    "net_pnl": r.net_pnl,
                    "exit_reason": r.exit_reason,
                    "market_regime": r.market_regime,
                    "ai_bias": r.ai_bias,
                    "is_simulated": r.is_simulated,
                    "ambiguous_intrabar": r.ambiguous_intrabar,
                }
                for r in rows
            ]

    def list_backtests(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.session() as sess:
            rows = sess.execute(
                select(BacktestResultRow).order_by(desc(BacktestResultRow.id)).limit(limit)
            ).scalars().all()
            return [
                {
                    "run_id": r.run_id,
                    "strategy_name": r.strategy_name,
                    "interval": r.interval,
                    "start_date": r.start_date,
                    "end_date": r.end_date,
                    "net_pnl": r.net_pnl,
                    "sharpe_ratio": r.sharpe_ratio,
                    "max_drawdown": r.max_drawdown,
                    "total_trades": r.total_trades,
                    "win_rate": r.win_rate,
                    "metrics": r.metrics,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]
