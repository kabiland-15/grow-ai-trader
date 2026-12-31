"""No-look-ahead HistoricalDataProvider enforcing event_ts <= ReplayClock.now()."""

from __future__ import annotations

from datetime import date, datetime

from trader.domain.clock import Clock
from trader.domain.models import Candle, Instrument, OptionSnapshot
from trader.market_data.instrument_master import InstrumentMaster


class HistoricalDataProvider:
    """Serves historical market data strictly filtered to timestamps <= clock.now()."""

    def __init__(
        self,
        clock: Clock,
        instrument_master: InstrumentMaster,
        underlying_candles: dict[str, list[Candle]] | None = None,
        option_snapshots: list[OptionSnapshot] | None = None,
    ) -> None:
        self._clock = clock
        self._instruments = instrument_master
        self._underlying_candles: dict[str, list[Candle]] = {}
        if underlying_candles:
            for key, items in underlying_candles.items():
                self._underlying_candles[key] = sorted(items, key=lambda c: c.timestamp)

        self._option_snapshots = sorted(option_snapshots or [], key=lambda s: s.timestamp)
        self._by_symbol_snaps: dict[str, list[OptionSnapshot]] = {}
        for snap in self._option_snapshots:
            self._by_symbol_snaps.setdefault(snap.groww_symbol, []).append(snap)

    def get_underlying_candles(self, symbol: str, interval: str, limit: int = 200) -> list[Candle]:
        cutoff = self._clock.now()
        key = f"{symbol}:{interval}"
        candles = self._underlying_candles.get(key) or self._underlying_candles.get(symbol, [])
        visible = [c for c in candles if c.timestamp <= cutoff]
        return visible[-limit:]

    def get_option_chain(
        self, underlying: str, expiry_date: date | None = None, as_of: datetime | None = None
    ) -> list[OptionSnapshot]:
        cutoff = min(as_of, self._clock.now()) if as_of else self._clock.now()
        target = underlying.upper()
        latest_by_sym: dict[str, OptionSnapshot] = {}

        for snap in self._option_snapshots:
            if snap.timestamp > cutoff:
                # Sorted chronologically; stop immediately to prevent look-ahead
                break
            if snap.underlying.upper() != target:
                continue
            if expiry_date is not None and snap.expiry_date != expiry_date:
                continue
            if snap.expiry_date < cutoff.date():
                continue
            latest_by_sym[snap.groww_symbol] = snap

        return sorted(
            latest_by_sym.values(),
            key=lambda s: (s.expiry_date, s.strike_price, s.option_type.value),
        )

    def get_available_expiries(self, underlying: str, as_of: date | None = None) -> list[date]:
        cutoff_date = as_of or self._clock.now().date()
        # Only expose expiries valid on or after simulated date
        return self._instruments.list_option_expiries(underlying, as_of=cutoff_date)

    def get_instrument(self, groww_symbol: str) -> Instrument | None:
        return self._instruments.get_by_groww_symbol(groww_symbol)

    def get_latest_price(self, groww_symbol: str, as_of: datetime | None = None) -> float | None:
        cutoff = min(as_of, self._clock.now()) if as_of else self._clock.now()
        snaps = self._by_symbol_snaps.get(groww_symbol)
        if snaps:
            latest = None
            for s in snaps:
                if s.timestamp > cutoff:
                    break
                latest = s
            if latest is not None:
                return latest.ltp

        candles = self._underlying_candles.get(groww_symbol, [])
        latest_c = None
        for c in candles:
            if c.timestamp > cutoff:
                break
            latest_c = c
        return latest_c.close if latest_c else None

    def get_latest_option_snapshot(
        self, groww_symbol: str, as_of: datetime | None = None
    ) -> OptionSnapshot | None:
        cutoff = min(as_of, self._clock.now()) if as_of else self._clock.now()
        snaps = self._by_symbol_snaps.get(groww_symbol, [])
        latest = None
        for s in snaps:
            if s.timestamp > cutoff:
                break
            latest = s
        return latest
