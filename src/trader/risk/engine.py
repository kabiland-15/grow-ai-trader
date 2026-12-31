"""Deterministic Risk Management Engine with final veto authority."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from trader.config import RiskLimitsConfig
from trader.domain.enums import RiskDecisionType
from trader.domain.models import MarginInfo, OrderRequest, Position, RiskDecision
from trader.risk.kill_switch import KillSwitch


class RiskEngine:
    """Validates every order deterministically. No AI agent or strategy may override rejection."""

    def __init__(self, limits: RiskLimitsConfig, kill_switch: KillSwitch) -> None:
        self.limits = limits
        self.kill_switch = kill_switch
        self._recent_orders: dict[str, datetime] = {}
        self._reconciliation_ok = True
        self._daily_trades: int = 0
        self._daily_realized_pnl: float = 0.0
        self._current_day: str | None = None

    def set_reconciliation_status(self, ok: bool) -> None:
        self._reconciliation_ok = ok

    @property
    def reconciliation_ok(self) -> bool:
        return self._reconciliation_ok

    def reset_daily_counters(self, trading_date: str | None = None) -> None:
        self._daily_trades = 0
        self._daily_realized_pnl = 0.0
        self._current_day = trading_date
        self._recent_orders.clear()

    def record_trade_result(self, realized_pnl: float, trading_date: str | None = None) -> None:
        if trading_date and self._current_day != trading_date:
            self.reset_daily_counters(trading_date)
        self._daily_realized_pnl += realized_pnl

    def record_entry_executed(self, trading_date: str | None = None) -> None:
        if trading_date and self._current_day != trading_date:
            self.reset_daily_counters(trading_date)
        self._daily_trades += 1

    def compute_position_size(
        self,
        capital: float,
        entry_price: float,
        stop_loss_price: float,
        lot_size: int,
    ) -> int:
        """Compute risk-bounded quantity in valid lot-size multiples."""
        if entry_price <= 0 or lot_size <= 0:
            return 0
        risk_per_unit = abs(entry_price - stop_loss_price)
        if risk_per_unit <= 0:
            return 0

        max_risk_inr = min(
            self.limits.max_risk_per_trade_inr,
            capital * (self.limits.max_risk_per_trade_pct / 100.0),
        )
        max_lots_by_risk = int(max_risk_inr // (risk_per_unit * lot_size))
        max_lots_by_exposure = int(self.limits.max_exposure_inr // (entry_price * lot_size))
        lots = max(0, min(max_lots_by_risk, max_lots_by_exposure, self.limits.max_lots_per_order))
        return lots * lot_size

    def evaluate(
        self,
        request: OrderRequest,
        open_positions: list[Position],
        margin: MarginInfo,
        daily_pnl: float | None = None,
        daily_trade_count: int | None = None,
        is_replay: bool = False,
    ) -> RiskDecision:
        now = request.timestamp
        day_str = now.strftime("%Y-%m-%d")
        if self._current_day != day_str:
            self.reset_daily_counters(day_str)

        eff_daily_pnl = self._daily_realized_pnl if daily_pnl is None else daily_pnl
        eff_daily_trades = self._daily_trades if daily_trade_count is None else daily_trade_count

        checks: dict[str, bool] = {}
        reasons: list[str] = []

        # Exit orders bypass entry throttles so open positions can always close safely
        if request.is_exit:
            checks["exit_allowed"] = True
            return RiskDecision(
                decision_id=f"rsk-{uuid.uuid4().hex[:12]}",
                order_reference_id=request.order_reference_id,
                timestamp=now,
                decision=RiskDecisionType.APPROVED,
                reasons=["Exit order approved to reduce risk."],
                approved_quantity=request.quantity,
                checks=checks,
                snapshot={"is_exit": True, "kill_switch": self.kill_switch.is_active},
            )

        # 1. Kill switch
        ks_ok = not self.kill_switch.is_active
        checks["kill_switch_inactive"] = ks_ok
        if not ks_ok:
            reasons.append("Emergency kill switch is ACTIVE. All new entries blocked.")

        # 2. Broker reconciliation gate
        recon_ok = True
        if self.limits.block_entries_on_reconciliation_failure and not self._reconciliation_ok:
            recon_ok = False
            reasons.append("Broker reconciliation failed; new entries blocked until resolved.")
        checks["reconciliation_ok"] = recon_ok

        # 3. Trading session window
        hh_mm = now.strftime("%H:%M")
        sess_ok = self.limits.session_start <= hh_mm <= self.limits.session_end
        checks["session_window"] = sess_ok
        if not sess_ok:
            reasons.append(
                f"Time {hh_mm} outside allowed entry session ({self.limits.session_start}-{self.limits.session_end})."
            )

        # 4. Daily loss limit
        loss_ok = eff_daily_pnl > -abs(self.limits.max_daily_loss_inr)
        checks["daily_loss_limit"] = loss_ok
        if not loss_ok:
            reasons.append(
                f"Daily loss limit reached (P&L ₹{eff_daily_pnl:.2f} <= -₹{self.limits.max_daily_loss_inr:.2f})."
            )

        # 5. Daily trades limit
        trades_ok = eff_daily_trades < self.limits.max_daily_trades
        checks["daily_trades_limit"] = trades_ok
        if not trades_ok:
            reasons.append(
                f"Max daily trades reached ({eff_daily_trades} >= {self.limits.max_daily_trades})."
            )

        # 6. Concurrent positions limit & no duplicate open contract overwrite
        active_positions = [p for p in open_positions if p.is_open]
        conc_ok = len(active_positions) < self.limits.max_concurrent_positions
        checks["concurrent_positions"] = conc_ok
        if not conc_ok:
            reasons.append(
                f"Max concurrent positions reached ({len(active_positions)} >= {self.limits.max_concurrent_positions})."
            )
        same_sym_open = any(p.groww_symbol == request.groww_symbol for p in active_positions)
        checks["no_duplicate_open_contract"] = not same_sym_open
        if same_sym_open:
            reasons.append(f"Open position already exists for {request.trading_symbol}; pyramiding disabled.")

        # 7. Stop-loss mandatory validation
        sl_ok = True
        if self.limits.require_stop_loss:
            if request.stop_loss_price is None or request.stop_loss_price <= 0:
                sl_ok = False
                reasons.append("Stop-loss price is mandatory for all new entries.")
            elif request.price is not None and request.stop_loss_price >= request.price:
                sl_ok = False
                reasons.append("For long option entries, stop-loss must be strictly below entry price.")
        checks["stop_loss_valid"] = sl_ok

        # 8. Lot-size multiple & max lots
        lot_ok = request.quantity > 0 and (request.quantity % request.lot_size == 0)
        lots = request.quantity // request.lot_size if request.lot_size > 0 else 0
        max_lot_ok = lots <= self.limits.max_lots_per_order
        checks["lot_multiple_valid"] = lot_ok and max_lot_ok
        if not lot_ok:
            reasons.append(f"Quantity {request.quantity} is not a multiple of lot size {request.lot_size}.")
        elif not max_lot_ok:
            reasons.append(f"Requested {lots} lots exceeds max_lots_per_order ({self.limits.max_lots_per_order}).")

        # 9. Exposure & margin validation
        est_price = request.price or 0.0
        order_value = est_price * request.quantity
        existing_exposure = sum(p.current_price * p.quantity for p in active_positions)
        exp_ok = (existing_exposure + order_value) <= self.limits.max_exposure_inr
        checks["max_exposure"] = exp_ok
        if not exp_ok:
            reasons.append(
                f"Total exposure ₹{existing_exposure + order_value:.2f} exceeds limit ₹{self.limits.max_exposure_inr:.2f}."
            )

        margin_ok = order_value <= margin.net_available
        checks["margin_available"] = margin_ok
        if not margin_ok:
            reasons.append(
                f"Insufficient margin: required ₹{order_value:.2f}, available ₹{margin.net_available:.2f}."
            )

        # 10. Per-trade risk check
        if request.stop_loss_price and est_price > request.stop_loss_price:
            trade_risk = (est_price - request.stop_loss_price) * request.quantity
            max_risk = self.limits.max_risk_per_trade_inr
            risk_ok = trade_risk <= max_risk
            checks["max_risk_per_trade"] = risk_ok
            if not risk_ok:
                reasons.append(
                    f"Per-trade risk ₹{trade_risk:.2f} exceeds max_risk_per_trade_inr ₹{max_risk:.2f}."
                )
        else:
            checks["max_risk_per_trade"] = sl_ok

        # 11. Spread & slippage checks
        spread_ok = request.spread_pct is None or request.spread_pct <= self.limits.max_spread_pct
        checks["max_spread"] = spread_ok
        if not spread_ok:
            reasons.append(
                f"Spread {request.spread_pct:.2f}% exceeds max {self.limits.max_spread_pct:.2f}%."
            )

        slip_ok = request.estimated_slippage_bps <= self.limits.max_slippage_bps
        checks["max_slippage"] = slip_ok
        if not slip_ok:
            reasons.append(
                f"Estimated slippage {request.estimated_slippage_bps:.1f}bps > max {self.limits.max_slippage_bps:.1f}bps."
            )

        # 12. Stale data check
        stale_ok = True
        if request.last_data_timestamp is not None and not is_replay:
            age_sec = (now - request.last_data_timestamp).total_seconds()
            if age_sec > self.limits.stale_data_seconds:
                stale_ok = False
                reasons.append(f"Market data stale ({age_sec:.1f}s > {self.limits.stale_data_seconds}s).")
        checks["data_fresh"] = stale_ok

        # 13. Duplicate order prevention
        dup_key = f"{request.strategy_name}:{request.groww_symbol}:{request.side.value}"
        prev_ts = self._recent_orders.get(dup_key)
        dup_ok = True
        if prev_ts is not None and (now - prev_ts).total_seconds() < self.limits.duplicate_window_seconds:
            dup_ok = False
            reasons.append(
                f"Duplicate order blocked within {self.limits.duplicate_window_seconds}s window for {request.trading_symbol}."
            )
        checks["duplicate_prevention"] = dup_ok

        approved = all(checks.values())
        if approved:
            self._recent_orders[dup_key] = now

        return RiskDecision(
            decision_id=f"rsk-{uuid.uuid4().hex[:12]}",
            order_reference_id=request.order_reference_id,
            timestamp=now,
            decision=RiskDecisionType.APPROVED if approved else RiskDecisionType.REJECTED,
            reasons=reasons or ["All deterministic risk checks passed."],
            approved_quantity=request.quantity if approved else 0,
            checks=checks,
            snapshot={
                "daily_pnl": round(eff_daily_pnl, 2),
                "daily_trades": eff_daily_trades,
                "open_positions": len(active_positions),
                "order_value": round(order_value, 2),
                "margin_available": round(margin.net_available, 2),
            },
        )

    def get_config_snapshot(self) -> dict[str, Any]:
        return {
            "limits": self.limits.model_dump(),
            "reconciliation_ok": self._reconciliation_ok,
            "daily_trades": self._daily_trades,
            "daily_realized_pnl": round(self._daily_realized_pnl, 2),
            "kill_switch": self.kill_switch.status(),
        }
