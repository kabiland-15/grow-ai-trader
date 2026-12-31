"""Shared OHLCV+OI candle builder used identically in replay and live trading."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from trader.domain.enums import DataProvenance, Exchange, Segment
from trader.domain.models import Candle
from trader.market_data.historical_fetcher import INTERVAL_MINUTES

IST = ZoneInfo("Asia/Kolkata")


def floor_to_interval(ts: datetime, interval_minutes: int) -> datetime:
    dt = ts.astimezone(IST) if ts.tzinfo else ts.replace(tzinfo=IST)
    # Align to NSE 09:15 session anchor
    anchor = dt.replace(hour=9, minute=15, second=0, microsecond=0)
    if dt < anchor:
        floored_min = (dt.minute // interval_minutes) * interval_minutes
        return dt.replace(minute=floored_min, second=0, microsecond=0)
    elapsed_minutes = int((dt - anchor).total_seconds() // 60)
    bucket = (elapsed_minutes // interval_minutes) * interval_minutes
    return anchor + timedelta(minutes=bucket)


class CandleBuilder:
    """Aggregates ticks into session-aligned OHLCV+OI candles with no look-ahead."""

    def __init__(
        self,
        interval: str = "5minute",
        exchange: Exchange = Exchange.NSE,
        segment: Segment = Segment.INDICES,
        provenance: DataProvenance = DataProvenance.LIVE_BROKER_DATA,
    ) -> None:
        self.interval = interval
        self.interval_minutes = INTERVAL_MINUTES.get(interval, 5)
        self.exchange = exchange
        self.segment = segment
        self.provenance = provenance
        self._active: dict[str, Candle] = {}
        self._closed: dict[str, list[Candle]] = {}

    def on_tick(
        self,
        symbol: str,
        price: float,
        timestamp: datetime,
        volume_delta: int = 0,
        open_interest: int | None = None,
    ) -> Candle | None:
        """Process one tick; returns a newly closed candle if the bucket rolled over."""
        bucket_start = floor_to_interval(timestamp, self.interval_minutes)
        bucket_end = bucket_start + timedelta(minutes=self.interval_minutes)
        current = self._active.get(symbol)
        closed_candle: Candle | None = None

        if current is None:
            self._active[symbol] = Candle(
                symbol=symbol,
                exchange=self.exchange,
                segment=self.segment,
                interval=self.interval,
                timestamp=bucket_start,
                close_timestamp=bucket_end,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=max(0, volume_delta),
                open_interest=open_interest,
                is_closed=False,
                provenance=self.provenance,
            )
            return None

        if bucket_start > current.timestamp:
            closed_candle = current.model_copy(update={"is_closed": True})
            self._closed.setdefault(symbol, []).append(closed_candle)
            self._active[symbol] = Candle(
                symbol=symbol,
                exchange=self.exchange,
                segment=self.segment,
                interval=self.interval,
                timestamp=bucket_start,
                close_timestamp=bucket_end,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=max(0, volume_delta),
                open_interest=open_interest,
                is_closed=False,
                provenance=self.provenance,
            )
            return closed_candle

        # Update active bucket
        current.high = max(current.high, price)
        current.low = min(current.low, price)
        current.close = price
        current.volume += max(0, volume_delta)
        if open_interest is not None:
            current.open_interest = open_interest
        return None

    def add_closed_candle(self, candle: Candle) -> None:
        """Directly append an already-closed candle (e.g., from historical feed)."""
        self._closed.setdefault(candle.symbol, []).append(candle.model_copy(update={"is_closed": True}))

    def get_closed_candles(self, symbol: str, limit: int | None = None) -> list[Candle]:
        items = self._closed.get(symbol, [])
        if limit is not None:
            return list(items[-limit:])
        return list(items)

    def get_active_candle(self, symbol: str) -> Candle | None:
        return self._active.get(symbol)

    def reset(self) -> None:
        self._active.clear()
        self._closed.clear()
