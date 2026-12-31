"""Groww live execution adapter with idempotency, timeout recovery, and reconciliation."""

from __future__ import annotations

from typing import Any

import httpx

from trader.domain.clock import Clock
from trader.domain.enums import Exchange, OrderSide, OrderStatus, OrderType, ProductType, Segment
from trader.domain.models import (
    Candle,
    MarginInfo,
    OrderRecord,
    OrderRequest,
    Position,
)
from trader.logging_setup import get_logger
from trader.market_data.groww_client import GrowwClientWrapper

logger = get_logger(__name__)

_GROWW_STATUS_MAP: dict[str, OrderStatus] = {
    "NEW": OrderStatus.ACKNOWLEDGED,
    "ACK": OrderStatus.ACKNOWLEDGED,
    "ACKNOWLEDGED": OrderStatus.ACKNOWLEDGED,
    "OPEN": OrderStatus.OPEN,
    "PENDING": OrderStatus.OPEN,
    "EXECUTED": OrderStatus.FILLED,
    "COMPLETE": OrderStatus.FILLED,
    "FILLED": OrderStatus.FILLED,
    "PARTIALLY_FILLED": OrderStatus.PARTIALLY_FILLED,
    "CANCELLED": OrderStatus.CANCELLED,
    "CANCELED": OrderStatus.CANCELLED,
    "REJECTED": OrderStatus.REJECTED,
    "FAILED": OrderStatus.REJECTED,
    "EXPIRED": OrderStatus.EXPIRED,
}


def map_groww_status(raw_status: str | None) -> OrderStatus:
    if not raw_status:
        return OrderStatus.UNKNOWN_RECONCILIATION
    return _GROWW_STATUS_MAP.get(raw_status.strip().upper(), OrderStatus.UNKNOWN_RECONCILIATION)


class LiveTradingDisabledError(PermissionError):
    """Raised if live execution is attempted without explicit LIVE_AUTO activation."""


class GrowwExecutionAdapter:
    """Production Groww order adapter — NEVER assumes failure on timeout; reconciles first."""

    def __init__(
        self,
        clock: Clock,
        client: GrowwClientWrapper,
        live_auto_enabled_fn: Any,
    ) -> None:
        self._clock = clock
        self._client = client
        self._live_auto_enabled_fn = live_auto_enabled_fn
        self._orders: dict[str, OrderRecord] = {}

    @property
    def is_simulated(self) -> bool:
        return False

    def _assert_live_enabled(self) -> None:
        if not self._live_auto_enabled_fn():
            raise LiveTradingDisabledError(
                "LIVE_AUTO execution is disabled. Explicit operator activation is required."
            )

    def submit_order(
        self,
        request: OrderRequest,
        market_price: float,
        bid: float | None = None,
        ask: float | None = None,
        candle: Candle | None = None,
    ) -> OrderRecord:
        self._assert_live_enabled()
        now = self._clock.now()

        # Idempotency guard: never re-submit an existing order_reference_id
        existing = self._orders.get(request.order_reference_id)
        if existing is not None:
            if existing.status == OrderStatus.UNKNOWN_RECONCILIATION:
                reconciled = self.reconcile_order(request.order_reference_id)
                if reconciled is not None:
                    return reconciled
            return existing

        pending = OrderRecord(
            order_reference_id=request.order_reference_id,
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
            status=OrderStatus.SUBMITTING,
            is_exit=request.is_exit,
            is_simulated=False,
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        self._orders[request.order_reference_id] = pending

        try:
            kwargs: dict[str, Any] = {
                "trading_symbol": request.trading_symbol,
                "quantity": request.quantity,
                "validity": request.validity.value,
                "exchange": request.exchange.value,
                "segment": request.segment.value,
                "product": request.product.value,
                "order_type": request.order_type.value,
                "transaction_type": request.side.value,
                "order_reference_id": request.order_reference_id,
            }
            if request.price is not None and request.order_type in (OrderType.LIMIT, OrderType.STOP_LOSS):
                kwargs["price"] = request.price
            if request.trigger_price is not None and request.order_type in (OrderType.STOP_LOSS, OrderType.STOP_LOSS_MARKET):
                kwargs["trigger_price"] = request.trigger_price

            resp = self._client.place_order(**kwargs)
            payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
            broker_oid = payload.get("groww_order_id") or payload.get("order_id")
            status = map_groww_status(payload.get("order_status") or payload.get("status") or "ACKNOWLEDGED")
            filled_qty = int(payload.get("filled_quantity", 0) or 0)
            avg_price = float(payload["average_fill_price"]) if payload.get("average_fill_price") is not None else None

            rec = pending.model_copy(
                update={
                    "broker_order_id": str(broker_oid) if broker_oid else None,
                    "status": status,
                    "filled_quantity": filled_qty,
                    "average_fill_price": avg_price,
                    "rejection_reason": payload.get("remark") if status == OrderStatus.REJECTED else None,
                    "updated_at": self._clock.now(),
                }
            )
            self._orders[request.order_reference_id] = rec
            logger.info(
                "groww_order_submitted",
                order_ref=request.order_reference_id,
                broker_order_id=rec.broker_order_id,
                status=rec.status.value,
            )
            return rec

        except (TimeoutError, ConnectionError, httpx.TimeoutException, httpx.NetworkError) as exc:
            # CRITICAL: Never assume failure on timeout! Enter reconciliation state.
            logger.error(
                "groww_order_timeout_reconciling",
                order_ref=request.order_reference_id,
                error=str(exc),
            )
            uncertain = pending.model_copy(
                update={
                    "status": OrderStatus.UNKNOWN_RECONCILIATION,
                    "rejection_reason": f"Network timeout; reconciliation required before retry: {exc}",
                    "updated_at": self._clock.now(),
                }
            )
            self._orders[request.order_reference_id] = uncertain
            reconciled = self.reconcile_order(request.order_reference_id)
            return reconciled or uncertain

        except Exception as exc:
            logger.error("groww_order_failed", order_ref=request.order_reference_id, error=str(exc))
            failed = pending.model_copy(
                update={
                    "status": OrderStatus.UNKNOWN_RECONCILIATION,
                    "rejection_reason": f"Unexpected broker error; verify order book: {exc}",
                    "updated_at": self._clock.now(),
                }
            )
            self._orders[request.order_reference_id] = failed
            return failed

    def modify_order(
        self,
        order_reference_id: str,
        quantity: int | None = None,
        price: float | None = None,
        trigger_price: float | None = None,
    ) -> OrderRecord:
        self._assert_live_enabled()
        rec = self._orders[order_reference_id]
        if not rec.broker_order_id:
            raise ValueError(f"Order {order_reference_id} has no broker_order_id yet.")
        kwargs: dict[str, Any] = {
            "groww_order_id": rec.broker_order_id,
            "segment": rec.segment.value,
            "order_type": rec.order_type.value,
        }
        if quantity is not None:
            kwargs["quantity"] = quantity
        if price is not None:
            kwargs["price"] = price
        if trigger_price is not None:
            kwargs["trigger_price"] = trigger_price
        resp = self._client.modify_order(**kwargs)
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        updated = rec.model_copy(
            update={
                "quantity": quantity if quantity is not None else rec.quantity,
                "requested_price": price if price is not None else rec.requested_price,
                "status": map_groww_status(payload.get("order_status") or rec.status.value),
                "updated_at": self._clock.now(),
            }
        )
        self._orders[order_reference_id] = updated
        return updated

    def cancel_order(self, order_reference_id: str) -> OrderRecord:
        self._assert_live_enabled()
        rec = self._orders[order_reference_id]
        if not rec.broker_order_id:
            updated = rec.model_copy(update={"status": OrderStatus.CANCELLED, "updated_at": self._clock.now()})
            self._orders[order_reference_id] = updated
            return updated
        resp = self._client.cancel_order(
            groww_order_id=rec.broker_order_id,
            segment=rec.segment.value,
        )
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        updated = rec.model_copy(
            update={
                "status": map_groww_status(payload.get("order_status") or "CANCELLED"),
                "updated_at": self._clock.now(),
            }
        )
        self._orders[order_reference_id] = updated
        return updated

    def reconcile_order(self, order_reference_id: str) -> OrderRecord | None:
        local = self._orders.get(order_reference_id)
        try:
            resp = self._client.get_order_list(timeout=5)
        except Exception as exc:
            logger.error("groww_reconcile_order_failed", order_ref=order_reference_id, error=str(exc))
            return local

        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        order_list = payload.get("order_list") or payload.get("orders") or []
        if isinstance(payload, list):
            order_list = payload

        for item in order_list:
            if (
                item.get("order_reference_id") == order_reference_id
                or (local and local.broker_order_id and item.get("groww_order_id") == local.broker_order_id)
            ):
                status = map_groww_status(item.get("order_status") or item.get("status"))
                filled = int(item.get("filled_quantity", 0) or 0)
                avg_px = (
                    float(item["average_fill_price"])
                    if item.get("average_fill_price") is not None
                    else (local.average_fill_price if local else None)
                )
                if local is not None:
                    updated = local.model_copy(
                        update={
                            "broker_order_id": str(item.get("groww_order_id") or local.broker_order_id or ""),
                            "status": status,
                            "filled_quantity": filled,
                            "average_fill_price": avg_px,
                            "rejection_reason": item.get("remark") if status == OrderStatus.REJECTED else None,
                            "updated_at": self._clock.now(),
                        }
                    )
                    self._orders[order_reference_id] = updated
                    return updated
        return local

    def get_order_status(self, order_reference_id: str) -> OrderRecord | None:
        return self.reconcile_order(order_reference_id)

    def get_order_book(self) -> list[OrderRecord]:
        resp = self._client.get_order_list(timeout=5)
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        rows = payload.get("order_list") or payload.get("orders") or []
        now = self._clock.now()
        results: list[OrderRecord] = []
        for item in rows:
            ref = str(item.get("order_reference_id") or item.get("groww_order_id") or "UNKNOWN")
            results.append(
                OrderRecord(
                    order_reference_id=ref,
                    broker_order_id=item.get("groww_order_id"),
                    strategy_name=item.get("strategy_name", "recovered"),
                    signal_id=item.get("signal_id", ""),
                    trading_symbol=str(item.get("trading_symbol", "")),
                    groww_symbol=str(item.get("groww_symbol") or f"NSE-{item.get('trading_symbol', '')}"),
                    exchange=Exchange.NSE,
                    segment=Segment.FNO if str(item.get("segment", "FNO")).upper() == "FNO" else Segment.CASH,
                    side=OrderSide.SELL if str(item.get("transaction_type", "BUY")).upper() == "SELL" else OrderSide.BUY,
                    order_type=OrderType.LIMIT if str(item.get("order_type", "LIMIT")).upper() == "LIMIT" else OrderType.MARKET,
                    product=ProductType.MIS if str(item.get("product", "MIS")).upper() == "MIS" else ProductType.NRML,
                    quantity=int(item.get("quantity", 0) or 0),
                    filled_quantity=int(item.get("filled_quantity", 0) or 0),
                    average_fill_price=float(item["average_fill_price"]) if item.get("average_fill_price") is not None else None,
                    status=map_groww_status(item.get("order_status") or item.get("status")),
                    is_simulated=False,
                    created_at=now,
                    updated_at=now,
                )
            )
        return results

    def get_positions(self) -> list[Position]:
        resp = self._client.get_positions_for_user(segment="FNO")
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        rows = payload.get("positions") or []
        now = self._clock.now()
        positions: list[Position] = []
        for item in rows:
            qty = int(item.get("quantity", 0) or 0)
            if qty == 0:
                continue
            sym = str(item.get("trading_symbol", ""))
            avg_px = float(item.get("net_price") or item.get("average_price") or 0.0)
            ltp = float(item.get("ltp") or avg_px)
            positions.append(
                Position(
                    position_id=f"brk-{sym}",
                    strategy_name="broker_recovered",
                    trading_symbol=sym,
                    groww_symbol=str(item.get("groww_symbol") or f"NSE-{sym}"),
                    exchange_token=str(item.get("exchange_token", "")),
                    segment=Segment.FNO,
                    quantity=qty,
                    lot_size=int(item.get("lot_size", 1) or 1),
                    average_entry_price=avg_px,
                    current_price=ltp,
                    unrealized_pnl=round((ltp - avg_px) * qty, 2),
                    realized_pnl=float(item.get("realised_pnl", 0.0) or 0.0),
                    opened_at=now,
                    updated_at=now,
                    is_open=True,
                )
            )
        return positions

    def get_margin(self) -> MarginInfo:
        resp = self._client.get_available_margin_details()
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        clear = float(payload.get("clear_cash", 0.0) or 0.0)
        fno_avail = float(
            payload.get("fno_margin_details", {}).get("option_buy_balance_available", clear)
            if isinstance(payload.get("fno_margin_details"), dict)
            else clear
        )
        used = float(payload.get("net_margin_used", 0.0) or 0.0)
        return MarginInfo(
            available_cash=clear,
            used_margin=used,
            net_available=fno_avail,
            timestamp=self._clock.now(),
            is_simulated=False,
        )

    def get_broker_health(self) -> dict[str, Any]:
        return {
            "broker": "GrowwExecutionAdapter",
            "simulated": False,
            "live_auto_enabled": bool(self._live_auto_enabled_fn()),
            "auth": self._client.auth.status(),
            "tracked_orders": len(self._orders),
        }
