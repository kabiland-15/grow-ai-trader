"""Deterministic ordered event models for replay and live streaming."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from trader.domain.enums import OrderStatus
from trader.domain.models import Candle, OptionSnapshot


class MarketEvent(BaseModel):
    event_id: str
    event_type: Literal["tick", "candle", "option_snapshot", "order_update"]
    timestamp: datetime
    priority: int = 10
    sequence: int = 0
    symbol: str


class TickEvent(MarketEvent):
    event_type: Literal["tick"] = "tick"
    ltp: float
    volume: int = 0
    open_interest: int | None = None
    bid: float | None = None
    ask: float | None = None
    bid_qty: int | None = None
    ask_qty: int | None = None


class CandleEvent(MarketEvent):
    event_type: Literal["candle"] = "candle"
    candle: Candle


class OptionSnapshotEvent(MarketEvent):
    event_type: Literal["option_snapshot"] = "option_snapshot"
    snapshot: OptionSnapshot


class OrderUpdateEvent(MarketEvent):
    event_type: Literal["order_update"] = "order_update"
    order_reference_id: str
    broker_order_id: str | None = None
    status: OrderStatus
    filled_quantity: int = 0
    average_price: float | None = None
    message: str = ""
    raw: dict = Field(default_factory=dict)
