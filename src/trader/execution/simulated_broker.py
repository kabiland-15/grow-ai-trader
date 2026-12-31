"""Realistic conservative SimulatedBroker for HISTORICAL_REPLAY and LIVE_PAPER."""

from __future__ import annotations

import uuid
from typing import Any

from trader.config import ChargeScheduleConfig
from trader.domain.clock import Clock
from trader.domain.enums import OrderSide, OrderStatus, OrderType
from trader.domain.models import (
    Candle,
    MarginInfo,
    OrderRecord,
    OrderRequest,
    Position,
)
from trader.execution.costs import IndiaOptionsCostCalculator


class SimulatedBroker:
    """Simulates fills, spread, slippage, Indian F&O costs, margin, partial fills, and ambiguity."""

    def __init__(
        self,
        clock: Clock,
        initial_capital: float = 200_000.0,
        slippage_bps: float = 5.0,
        spread_bps: float = 10.0,
        order_latency_ms: int = 250,
        partial_fill_ratio: float | None = None,
        ambiguous_intrabar_policy: str = "STOP_LOSS_FIRST",
        charges: ChargeScheduleConfig | None = None,
    ) -> None:
        self._clock = clock
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.slippage_bps = slippage_bps
        self.spread_bps = spread_bps
        self.order_latency_ms = order_latency_ms
        self.partial_fill_ratio = partial_fill_ratio
        self.ambiguous_intrabar_policy = ambiguous_intrabar_policy
        self._cost_calc = IndiaOptionsCostCalculator(charges or ChargeScheduleConfig())
        self._orders: dict[str, OrderRecord] = {}
        self._positions: dict[str, Position] = {}
        self._reject_next_reason: str | None = None

    @property
    def is_simulated(self) -> bool:
        return True

    def reset(self, initial_capital: float | None = None) -> None:
        if initial_capital is not None:
            self.initial_capital = initial_capital
        self.cash = self.initial_capital
        self._orders.clear()
        self._positions.clear()
        self._reject_next_reason = None

    def force_reject_next(self, reason: str) -> None:
        self._reject_next_reason = reason

    def _conservative_fill_price(
        self,
        side: OrderSide,
        market_price: float,
        bid: float | None = None,
        ask: float | None = None,
        slippage_bps_override: float | None = None,
    ) -> float:
        slip_bps = self.slippage_bps if slippage_bps_override is None else slippage_bps_override
        if bid is not None and ask is not None and bid > 0 and ask >= bid:
            base = ask if side == OrderSide.BUY else bid
        else:
            half_spread = market_price * (self.spread_bps / 2.0 / 10_000.0)
            base = market_price + half_spread if side == OrderSide.BUY else market_price - half_spread

        slip = base * (slip_bps / 10_000.0)
        fill = base + slip if side == OrderSide.BUY else base - slip
        # Round to NSE 0.05 tick size conservatively
        tick = 0.05
        if side == OrderSide.BUY:
            return round(((int(fill / tick + 0.9999)) * tick), 2)
        return max(tick, round(((int(fill / tick)) * tick), 2))

    def submit_order(
        self,
        request: OrderRequest,
        market_price: float,
        bid: float | None = None,
        ask: float | None = None,
        candle: Candle | None = None,
    ) -> OrderRecord:
        now = self._clock.now()
        # Idempotency check
        if request.order_reference_id in self._orders:
            return self._orders[request.order_reference_id]

        broker_oid = f"SIM-{uuid.uuid4().hex[:12].upper()}"

        if self._reject_next_reason:
            reason = self._reject_next_reason
            self._reject_next_reason = None
            rec = OrderRecord(
                order_reference_id=request.order_reference_id,
                broker_order_id=broker_oid,
                strategy_name=request.strategy_name,
                signal_id=request.signal_id,
                trading_symbol=request.trading_symbol,
                groww_symbol=request.groww_symbol,
                exchange=request.exchange,
                segment=request.segment,
                side=request.side,
                order_type=request.order_type,
                product=request.product,
                validity=request.validity,
                quantity=request.quantity,
                lot_size=request.lot_size,
                requested_price=request.price or market_price,
                status=OrderStatus.REJECTED,
                is_exit=request.is_exit,
                is_simulated=True,
                rejection_reason=reason,
                created_at=now,
                updated_at=now,
                metadata=request.metadata,
            )
            self._orders[request.order_reference_id] = rec
            return rec

        fill_price = self._conservative_fill_price(
            request.side,
            market_price,
            bid=bid,
            ask=ask,
            slippage_bps_override=request.estimated_slippage_bps or self.slippage_bps,
        )

        # Conservative LIMIT fill check when candle is supplied
        if request.order_type == OrderType.LIMIT and request.price is not None and not request.is_exit:
            if request.side == OrderSide.BUY and fill_price > request.price * 1.01:
                rec = OrderRecord(
                    order_reference_id=request.order_reference_id,
                    broker_order_id=broker_oid,
                    strategy_name=request.strategy_name,
                    signal_id=request.signal_id,
                    trading_symbol=request.trading_symbol,
                    groww_symbol=request.groww_symbol,
                    exchange=request.exchange,
                    segment=request.segment,
                    side=request.side,
                    order_type=request.order_type,
                    product=request.product,
                    validity=request.validity,
                    quantity=request.quantity,
                    lot_size=request.lot_size,
                    requested_price=request.price,
                    status=OrderStatus.OPEN,
                    is_exit=request.is_exit,
                    is_simulated=True,
                    created_at=now,
                    updated_at=now,
                    metadata=request.metadata,
                )
                self._orders[request.order_reference_id] = rec
                return rec

        fill_qty = request.quantity
        status = OrderStatus.FILLED
        if self.partial_fill_ratio is not None and 0.0 < self.partial_fill_ratio < 1.0:
            raw_qty = int(request.quantity * self.partial_fill_ratio)
            lot = max(1, request.lot_size)
            partial_qty = (raw_qty // lot) * lot
            if 0 < partial_qty < request.quantity:
                fill_qty = partial_qty
                status = OrderStatus.PARTIALLY_FILLED

        costs = self._cost_calc.calculate(fill_price, fill_qty, request.side)
        notional = fill_price * fill_qty

        if request.side == OrderSide.BUY:
            required = notional + costs.total
            if required > self.cash:
                rec = OrderRecord(
                    order_reference_id=request.order_reference_id,
                    broker_order_id=broker_oid,
                    strategy_name=request.strategy_name,
                    signal_id=request.signal_id,
                    trading_symbol=request.trading_symbol,
                    groww_symbol=request.groww_symbol,
                    exchange=request.exchange,
                    segment=request.segment,
                    side=request.side,
                    order_type=request.order_type,
                    product=request.product,
                    validity=request.validity,
                    quantity=request.quantity,
                    lot_size=request.lot_size,
                    requested_price=request.price or market_price,
                    status=OrderStatus.REJECTED,
                    is_exit=request.is_exit,
                    is_simulated=True,
                    rejection_reason=f"Insufficient simulated margin: need ₹{required:.2f}, have ₹{self.cash:.2f}.",
                    created_at=now,
                    updated_at=now,
                    metadata=request.metadata,
                )
                self._orders[request.order_reference_id] = rec
                return rec
            self.cash -= required
            existing_pos = self._positions.get(request.groww_symbol)
            if existing_pos and existing_pos.is_open:
                total_qty = existing_pos.quantity + fill_qty
                avg_px = (
                    (existing_pos.average_entry_price * existing_pos.quantity)
                    + (fill_price * fill_qty)
                ) / total_qty
                existing_pos.quantity = total_qty
                existing_pos.average_entry_price = round(avg_px, 2)
                existing_pos.current_price = fill_price
                existing_pos.entry_costs = round(existing_pos.entry_costs + costs.total, 2)
                existing_pos.updated_at = now
            else:
                self._positions[request.groww_symbol] = Position(
                    position_id=f"pos-{uuid.uuid4().hex[:10]}",
                    strategy_name=request.strategy_name,
                    trading_symbol=request.trading_symbol,
                    groww_symbol=request.groww_symbol,
                    exchange_token=request.exchange_token,
                    segment=request.segment,
                    lot_size=request.lot_size,
                    quantity=fill_qty,
                    average_entry_price=fill_price,
                    current_price=fill_price,
                    stop_loss_price=request.stop_loss_price,
                    target_price=request.target_price,
                    entry_costs=costs.total,
                    opened_at=now,
                    updated_at=now,
                    is_open=True,
                    entry_order_ref=request.order_reference_id,
                    signal_id=request.signal_id,
                )
        else:
            # Selling / closing long option position
            self.cash += max(0.0, notional - costs.total)
            pos = self._positions.get(request.groww_symbol)
            if pos:
                remaining = pos.quantity - fill_qty
                if remaining <= 0:
                    pos.is_open = False
                    pos.quantity = 0
                else:
                    pos.quantity = remaining
                pos.current_price = fill_price
                pos.updated_at = now

        rec = OrderRecord(
            order_reference_id=request.order_reference_id,
            broker_order_id=broker_oid,
            strategy_name=request.strategy_name,
            signal_id=request.signal_id,
            trading_symbol=request.trading_symbol,
            groww_symbol=request.groww_symbol,
            exchange=request.exchange,
            segment=request.segment,
            side=request.side,
            order_type=request.order_type,
            product=request.product,
            validity=request.validity,
            quantity=request.quantity,
            filled_quantity=fill_qty,
            lot_size=request.lot_size,
            requested_price=request.price or market_price,
            average_fill_price=fill_price,
            stop_loss_price=request.stop_loss_price,
            target_price=request.target_price,
            status=status,
            is_exit=request.is_exit,
            is_simulated=True,
            costs=costs,
            created_at=now,
            updated_at=now,
            ambiguous_intrabar=bool(request.metadata.get("ambiguous_intrabar", False)),
            fill_assumption=request.metadata.get("fill_assumption")
            or f"conservative_spread_{self.spread_bps}bps_slippage_{self.slippage_bps}bps",
            metadata=request.metadata,
        )
        self._orders[request.order_reference_id] = rec
        return rec

    def modify_order(
        self,
        order_reference_id: str,
        quantity: int | None = None,
        price: float | None = None,
        trigger_price: float | None = None,
    ) -> OrderRecord:
        rec = self._orders[order_reference_id]
        if rec.status not in (OrderStatus.OPEN, OrderStatus.ACKNOWLEDGED):
            return rec
        updates: dict[str, Any] = {"updated_at": self._clock.now()}
        if quantity is not None:
            updates["quantity"] = quantity
        if price is not None:
            updates["requested_price"] = price
        rec = rec.model_copy(update=updates)
        self._orders[order_reference_id] = rec
        return rec

    def cancel_order(self, order_reference_id: str) -> OrderRecord:
        rec = self._orders[order_reference_id]
        if rec.status in (OrderStatus.OPEN, OrderStatus.ACKNOWLEDGED, OrderStatus.PARTIALLY_FILLED):
            rec = rec.model_copy(
                update={"status": OrderStatus.CANCELLED, "updated_at": self._clock.now()}
            )
            self._orders[order_reference_id] = rec
        return rec

    def get_order_status(self, order_reference_id: str) -> OrderRecord | None:
        return self._orders.get(order_reference_id)

    def get_order_book(self) -> list[OrderRecord]:
        return list(self._orders.values())

    def get_positions(self) -> list[Position]:
        return [p for p in self._positions.values() if p.is_open]

    def get_margin(self) -> MarginInfo:
        used = sum(p.current_price * p.quantity for p in self._positions.values() if p.is_open)
        return MarginInfo(
            available_cash=round(self.cash, 2),
            used_margin=round(used, 2),
            collateral=0.0,
            net_available=round(self.cash, 2),
            timestamp=self._clock.now(),
            is_simulated=True,
        )

    def reconcile_order(self, order_reference_id: str) -> OrderRecord | None:
        return self._orders.get(order_reference_id)

    def get_broker_health(self) -> dict[str, Any]:
        return {
            "broker": "SimulatedBroker",
            "connected": True,
            "simulated": True,
            "open_positions": len(self.get_positions()),
            "total_orders": len(self._orders),
            "cash": round(self.cash, 2),
        }
