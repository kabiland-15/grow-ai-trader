"""Shared PositionManager handling open positions, MTM, SL/Target checks, and TradeRecords."""

from __future__ import annotations

import uuid
from datetime import datetime

from trader.domain.models import Position, TradeRecord


class PositionManager:
    def __init__(self, ambiguous_intrabar_policy: str = "STOP_LOSS_FIRST") -> None:
        self._open: dict[str, Position] = {}
        self._trades: list[TradeRecord] = []
        self.ambiguous_intrabar_policy = ambiguous_intrabar_policy

    def reset(self) -> None:
        self._open.clear()
        self._trades.clear()

    def register_open(self, position: Position) -> None:
        existing = self._open.get(position.groww_symbol)
        if existing and existing.is_open:
            total_qty = existing.quantity + position.quantity
            avg_px = (
                (existing.average_entry_price * existing.quantity)
                + (position.average_entry_price * position.quantity)
            ) / total_qty
            existing.quantity = total_qty
            existing.average_entry_price = round(avg_px, 2)
            existing.current_price = position.current_price
            existing.entry_costs = round(existing.entry_costs + position.entry_costs, 2)
            existing.updated_at = position.updated_at
            return
        self._open[position.groww_symbol] = position

    def open_positions(self) -> list[Position]:
        return [p for p in self._open.values() if p.is_open]

    def all_trades(self) -> list[TradeRecord]:
        return list(self._trades)

    def update_mark_to_market(self, groww_symbol: str, ltp: float, timestamp: datetime) -> None:
        pos = self._open.get(groww_symbol)
        if pos and pos.is_open:
            pos.current_price = ltp
            pos.unrealized_pnl = round((ltp - pos.average_entry_price) * pos.quantity, 2)
            pos.updated_at = timestamp

    def check_sl_target_on_candle(
        self,
        groww_symbol: str,
        candle_high: float,
        candle_low: float,
        candle_close: float,
        timestamp: datetime,
        force_eod_time: str | None = None,
    ) -> tuple[str, float, bool, str | None] | None:
        """Check whether an open long option position hit SL, target, or EOD square-off.

        Returns (exit_reason, reference_price, ambiguous_intrabar, fill_assumption) or None.
        """
        pos = self._open.get(groww_symbol)
        if not pos or not pos.is_open:
            return None

        sl = pos.stop_loss_price
        tgt = pos.target_price
        hit_sl = sl is not None and candle_low <= sl
        hit_tgt = tgt is not None and candle_high >= tgt

        if hit_sl and hit_tgt:
            # Conservative policy when intrabar sequence is unknown
            if self.ambiguous_intrabar_policy == "STOP_LOSS_FIRST":
                return ("STOP_LOSS_AMBIGUOUS", float(sl), True, "STOP_LOSS_FIRST_CONSERVATIVE")
            return ("TARGET_AMBIGUOUS", float(tgt), True, "TARGET_FIRST")
        if hit_sl and sl is not None:
            return ("STOP_LOSS", float(sl), False, "exact_candle_trigger")
        if hit_tgt and tgt is not None:
            return ("TARGET", float(tgt), False, "exact_candle_trigger")

        if force_eod_time and timestamp.strftime("%H:%M") >= force_eod_time:
            return ("EOD_SQUARE_OFF", float(candle_close), False, "eod_close")
        return None

    def close_position(
        self,
        groww_symbol: str,
        exit_price: float,
        exit_time: datetime,
        exit_costs: float,
        exit_reason: str,
        is_simulated: bool = True,
        market_regime: str = "UNKNOWN",
        ai_bias: str | None = None,
        ai_confidence: float | None = None,
        ambiguous_intrabar: bool = False,
        fill_assumption: str | None = None,
    ) -> TradeRecord | None:
        pos = self._open.pop(groww_symbol, None)
        if not pos:
            return None
        gross = round((exit_price - pos.average_entry_price) * pos.quantity, 2)
        total_costs = round(pos.entry_costs + exit_costs, 2)
        net = round(gross - total_costs, 2)
        holding_sec = max(0.0, (exit_time - pos.opened_at).total_seconds())

        pos.is_open = False
        pos.current_price = exit_price
        pos.realized_pnl = net
        pos.unrealized_pnl = 0.0
        pos.updated_at = exit_time

        trade = TradeRecord(
            trade_id=f"trd-{uuid.uuid4().hex[:12]}",
            strategy_name=pos.strategy_name,
            signal_id=pos.signal_id,
            trading_symbol=pos.trading_symbol,
            groww_symbol=pos.groww_symbol,
            option_type=pos.option_type.value if pos.option_type else None,
            strike_price=pos.strike_price,
            expiry_date=pos.expiry_date,
            quantity=pos.quantity,
            lot_size=pos.lot_size,
            entry_time=pos.opened_at,
            exit_time=exit_time,
            entry_price=pos.average_entry_price,
            exit_price=exit_price,
            gross_pnl=gross,
            total_costs=total_costs,
            net_pnl=net,
            exit_reason=exit_reason,
            entry_reason=pos.entry_reason,
            market_regime=market_regime,
            ai_bias=ai_bias or pos.ai_bias_at_entry,
            ai_confidence=ai_confidence,
            is_simulated=is_simulated,
            ambiguous_intrabar=ambiguous_intrabar,
            fill_assumption=fill_assumption,
            holding_seconds=round(holding_sec, 1),
        )
        self._trades.append(trade)
        return trade

    def total_realized_pnl(self) -> float:
        return round(sum(t.net_pnl for t in self._trades), 2)

    def total_unrealized_pnl(self) -> float:
        return round(sum(p.unrealized_pnl for p in self._open.values() if p.is_open), 2)
