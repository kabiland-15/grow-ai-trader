"""Live Groww DataProvider wrapping REST quotes, option chain, and GrowwFeed."""

from __future__ import annotations

import threading
from datetime import date, datetime
from typing import Any, Callable

from trader.domain.clock import Clock
from trader.domain.enums import DataProvenance, OptionType
from trader.domain.models import Candle, Instrument, OptionGreeks, OptionSnapshot
from trader.logging_setup import get_logger
from trader.market_data.candle_builder import CandleBuilder
from trader.market_data.groww_client import GrowwClientWrapper
from trader.market_data.instrument_master import InstrumentMaster

logger = get_logger(__name__)


class GrowwLiveDataProvider:
    """Provides live market data from GrowwAPI + optional GrowwFeed WebSocket stream."""

    def __init__(
        self,
        clock: Clock,
        client: GrowwClientWrapper,
        instrument_master: InstrumentMaster,
        candle_builder: CandleBuilder,
    ) -> None:
        self._clock = clock
        self._client = client
        self._instruments = instrument_master
        self._candle_builder = candle_builder
        self._latest_prices: dict[str, float] = {}
        self._lock = threading.RLock()
        self._feed: Any = None
        self._feed_thread: threading.Thread | None = None

    def update_live_price(self, groww_symbol: str, price: float) -> None:
        with self._lock:
            self._latest_prices[groww_symbol] = price

    def get_underlying_candles(self, symbol: str, interval: str, limit: int = 200) -> list[Candle]:
        return self._candle_builder.get_closed_candles(symbol, limit=limit)

    def get_available_expiries(self, underlying: str, as_of: date | None = None) -> list[date]:
        return self._instruments.list_option_expiries(
            underlying, as_of=as_of or self._clock.now().date()
        )

    def get_instrument(self, groww_symbol: str) -> Instrument | None:
        return self._instruments.get_by_groww_symbol(groww_symbol)

    def get_latest_price(self, groww_symbol: str, as_of: datetime | None = None) -> float | None:
        with self._lock:
            if groww_symbol in self._latest_prices:
                return self._latest_prices[groww_symbol]
        inst = self._instruments.get_by_groww_symbol(groww_symbol)
        if not inst:
            return None
        try:
            resp = self._client.get_quote(
                exchange=inst.exchange.value,
                segment=inst.segment.value,
                trading_symbol=inst.trading_symbol,
            )
            payload = resp.get("payload", resp)
            ltp = payload.get("last_price") or payload.get("ltp")
            if ltp is not None:
                val = float(ltp)
                self.update_live_price(groww_symbol, val)
                return val
        except Exception as exc:
            logger.warning("live_quote_failed", symbol=groww_symbol, error=str(exc))
        return None

    def get_option_chain(
        self, underlying: str, expiry_date: date | None = None, as_of: datetime | None = None
    ) -> list[OptionSnapshot]:
        expiries = self.get_available_expiries(underlying, as_of=self._clock.now().date())
        target_expiry = expiry_date or (expiries[0] if expiries else None)
        if target_expiry is None:
            return []

        try:
            resp = self._client.get_option_chain(
                exchange="NSE",
                underlying=underlying,
                expiry_date=target_expiry.isoformat(),
            )
        except Exception as exc:
            logger.warning("live_option_chain_failed", underlying=underlying, error=str(exc))
            return []

        payload = resp.get("payload", resp) if isinstance(resp, dict) else {}
        chain = payload.get("option_chain", {}) if isinstance(payload, dict) else {}
        spot = payload.get("underlying_ltp")
        now = self._clock.now()
        snapshots: list[OptionSnapshot] = []

        for strike_str, sides in chain.items():
            try:
                strike = float(strike_str)
            except ValueError:
                continue
            for side_key, opt_type in (("CE", OptionType.CE), ("PE", OptionType.PE)):
                entry = sides.get(side_key) if isinstance(sides, dict) else None
                if not entry:
                    continue
                trading_symbol = entry.get("trading_symbol", "")
                groww_symbol = entry.get("groww_symbol") or f"NSE-{trading_symbol}"
                inst = self._instruments.get_by_groww_symbol(groww_symbol)
                greeks_raw = entry.get("greeks") or {}
                greeks = (
                    OptionGreeks(
                        delta=greeks_raw.get("delta"),
                        gamma=greeks_raw.get("gamma"),
                        theta=greeks_raw.get("theta"),
                        vega=greeks_raw.get("vega"),
                        rho=greeks_raw.get("rho"),
                        iv=greeks_raw.get("iv") or entry.get("implied_volatility"),
                        is_estimated=False,
                        source="groww_live",
                    )
                    if greeks_raw
                    else None
                )
                snapshots.append(
                    OptionSnapshot(
                        timestamp=now,
                        underlying=underlying,
                        underlying_price=float(spot) if spot is not None else None,
                        expiry_date=target_expiry,
                        strike_price=strike,
                        option_type=opt_type,
                        groww_symbol=groww_symbol,
                        trading_symbol=trading_symbol,
                        exchange_token=inst.exchange_token if inst else str(entry.get("exchange_token", "")),
                        lot_size=inst.lot_size if inst else int(entry.get("lot_size", 1)),
                        ltp=float(entry.get("ltp", 0.0)),
                        bid=float(entry["bid_price"]) if entry.get("bid_price") is not None else None,
                        ask=float(entry["offer_price"]) if entry.get("offer_price") is not None else None,
                        volume=int(entry.get("volume", 0) or 0),
                        open_interest=int(entry["open_interest"]) if entry.get("open_interest") is not None else None,
                        greeks=greeks,
                        provenance=DataProvenance.LIVE_BROKER_DATA,
                    )
                )
        return sorted(snapshots, key=lambda s: (s.strike_price, s.option_type.value))

    def start_feed_thread(
        self,
        instruments: list[dict[str, str]],
        on_data_received: Callable[[dict[str, Any]], None],
    ) -> bool:
        try:
            from growwapi import GrowwFeed
        except ImportError:
            logger.warning("groww_feed_sdk_unavailable")
            return False

        self._feed = GrowwFeed(self._client.sdk)
        self._feed.subscribe_ltp(instruments, on_data_received=on_data_received)

        def _run() -> None:
            try:
                self._feed.consume()
            except Exception as exc:
                logger.error("groww_feed_stream_error", error=str(exc))

        self._feed_thread = threading.Thread(target=_run, daemon=True, name="groww-feed")
        self._feed_thread.start()
        logger.info("groww_feed_started", instrument_count=len(instruments))
        return True
