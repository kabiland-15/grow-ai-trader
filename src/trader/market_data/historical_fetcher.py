"""Historical candle fetcher honoring Groww API chunking limits with local caching."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from trader.domain.enums import DataProvenance, Exchange, Segment
from trader.domain.models import Candle
from trader.logging_setup import get_logger
from trader.market_data.groww_client import GrowwClientWrapper
from trader.persistence.repositories import TradingRepository

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")

# Groww Backtesting API max duration per request (days)
INTERVAL_MAX_DAYS: dict[str, int] = {
    "1minute": 30,
    "2minute": 30,
    "3minute": 30,
    "5minute": 30,
    "10minute": 90,
    "15minute": 90,
    "30minute": 90,
    "1hour": 180,
    "4hour": 180,
    "1day": 180,
    "1week": 180,
    "1month": 180,
}

INTERVAL_MINUTES: dict[str, int] = {
    "1minute": 1,
    "2minute": 2,
    "3minute": 3,
    "5minute": 5,
    "10minute": 10,
    "15minute": 15,
    "30minute": 30,
    "1hour": 60,
    "4hour": 240,
    "1day": 1440,
}


def compute_date_chunks(
    start_dt: datetime, end_dt: datetime, interval: str
) -> list[tuple[datetime, datetime]]:
    max_days = INTERVAL_MAX_DAYS.get(interval, 30)
    if end_dt <= start_dt:
        return []
    chunks: list[tuple[datetime, datetime]] = []
    cursor = start_dt
    while cursor < end_dt:
        chunk_end = min(cursor + timedelta(days=max_days), end_dt)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(seconds=1)
    return chunks


def _parse_candle_timestamp(raw: Any) -> datetime:
    if isinstance(raw, (int, float)):
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=IST)
    s = str(raw).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return datetime.fromisoformat(s).astimezone(IST)


class HistoricalDataFetcher:
    """Downloads Groww historical OHLCV+OI candles in chunks with disk & DB caching."""

    def __init__(
        self,
        client: GrowwClientWrapper,
        cache_dir: str | Path,
        repository: TradingRepository | None = None,
    ) -> None:
        self._client = client
        self._cache_dir = Path(cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._repo = repository

    def _cache_path(
        self, groww_symbol: str, interval: str, start_dt: datetime, end_dt: datetime
    ) -> Path:
        safe_sym = groww_symbol.replace("/", "_").replace(":", "_")
        key = f"{safe_sym}_{interval}_{start_dt.strftime('%Y%m%d_%H%M')}_{end_dt.strftime('%Y%m%d_%H%M')}.json"
        return self._cache_dir / key

    def fetch_candles(
        self,
        groww_symbol: str,
        start_dt: datetime,
        end_dt: datetime,
        interval: str = "5minute",
        exchange: Exchange = Exchange.NSE,
        segment: Segment = Segment.INDICES,
        use_cache: bool = True,
    ) -> list[Candle]:
        cache_file = self._cache_path(groww_symbol, interval, start_dt, end_dt)
        if use_cache and cache_file.exists():
            raw_list = json.loads(cache_file.read_text(encoding="utf-8"))
            return [Candle.model_validate(item) for item in raw_list]

        chunks = compute_date_chunks(start_dt, end_dt, interval)
        minutes = INTERVAL_MINUTES.get(interval, 5)
        seen: dict[datetime, Candle] = {}
        # Groww backtesting APIs accept CASH and FNO only; map index requests to CASH.
        groww_segment = "CASH" if segment in {Segment.INDICES, Segment.CASH} else segment.value

        for c_start, c_end in chunks:
            resp = self._client.get_historical_candles(
                exchange=exchange.value,
                segment=groww_segment,
                groww_symbol=groww_symbol,
                start_time=c_start.strftime("%Y-%m-%d %H:%M:%S"),
                end_time=c_end.strftime("%Y-%m-%d %H:%M:%S"),
                candle_interval=interval,
            )
            payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
            rows = payload.get("candles", []) if isinstance(payload, dict) else []
            for row in rows:
                if len(row) < 5:
                    continue
                ts = _parse_candle_timestamp(row[0])
                oi = int(row[6]) if len(row) > 6 and row[6] is not None else None
                candle = Candle(
                    symbol=groww_symbol,
                    exchange=exchange,
                    segment=segment,
                    interval=interval,
                    timestamp=ts,
                    close_timestamp=ts + timedelta(minutes=minutes),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=int(row[5]) if len(row) > 5 and row[5] is not None else 0,
                    open_interest=oi,
                    is_closed=True,
                    provenance=DataProvenance.HISTORICAL_FACT,
                )
                seen[ts] = candle

        candles = [seen[k] for k in sorted(seen.keys())]
        if use_cache and candles:
            cache_file.write_text(
                json.dumps([c.model_dump(mode="json") for c in candles]),
                encoding="utf-8",
            )
        if self._repo and candles:
            self._repo.upsert_candles(candles)
        logger.info(
            "historical_candles_fetched",
            symbol=groww_symbol,
            interval=interval,
            count=len(candles),
            chunks=len(chunks),
        )
        return candles

    def fetch_expiries(
        self, underlying: str, year: int, month: int, exchange: Exchange = Exchange.NSE
    ) -> list[str]:
        resp = self._client.get_expiries(
            exchange=exchange.value,
            underlying_symbol=underlying,
            year=year,
            month=month,
        )
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        return list(payload.get("expiries", [])) if isinstance(payload, dict) else []

    def fetch_contracts(
        self, underlying: str, expiry_date: str, exchange: Exchange = Exchange.NSE
    ) -> list[str]:
        resp = self._client.get_contracts(
            exchange=exchange.value,
            underlying_symbol=underlying,
            expiry_date=expiry_date,
        )
        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        return list(payload.get("contracts", [])) if isinstance(payload, dict) else []
