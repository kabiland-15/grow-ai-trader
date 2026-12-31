"""Dependency-inversion protocols separating data providers and execution adapters."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Protocol

from trader.domain.models import (
    Candle,
    Instrument,
    MarginInfo,
    OptionSnapshot,
    OrderRecord,
    OrderRequest,
    Position,
)


class DataProvider(Protocol):
    def get_underlying_candles(self, symbol: str, interval: str, limit: int = 200) -> list[Candle]:
        ...

    def get_option_chain(
        self, underlying: str, expiry_date: date | None = None, as_of: datetime | None = None
    ) -> list[OptionSnapshot]:
        ...

    def get_available_expiries(
        self, underlying: str, as_of: date | None = None
    ) -> list[date]:
        ...

    def get_instrument(self, groww_symbol: str) -> Instrument | None:
        ...

    def get_latest_price(self, groww_symbol: str, as_of: datetime | None = None) -> float | None:
        ...


class ExecutionAdapter(Protocol):
    @property
    def is_simulated(self) -> bool:
        ...

    def submit_order(
        self,
        request: OrderRequest,
        market_price: float,
        bid: float | None = None,
        ask: float | None = None,
        candle: Candle | None = None,
    ) -> OrderRecord:
        ...

    def modify_order(
        self,
        order_reference_id: str,
        quantity: int | None = None,
        price: float | None = None,
        trigger_price: float | None = None,
    ) -> OrderRecord:
        ...

    def cancel_order(self, order_reference_id: str) -> OrderRecord:
        ...

    def get_order_status(self, order_reference_id: str) -> OrderRecord | None:
        ...

    def get_order_book(self) -> list[OrderRecord]:
        ...

    def get_positions(self) -> list[Position]:
        ...

    def get_margin(self) -> MarginInfo:
        ...

    def reconcile_order(self, order_reference_id: str) -> OrderRecord | None:
        ...

    def get_broker_health(self) -> dict[str, Any]:
        ...
