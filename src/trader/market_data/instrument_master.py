"""Dynamic Groww Instrument Master loader & query engine (zero hardcoded contract specs)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from trader.domain.enums import DataProvenance, Exchange, InstrumentType, OptionType, Segment
from trader.domain.models import Instrument
from trader.logging_setup import get_logger

logger = get_logger(__name__)


def _parse_date(val: Any) -> date | None:
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d%b%y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _parse_float(val: Any) -> float | None:
    if val in (None, "", "None", "null"):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_int(val: Any, default: int = 1) -> int:
    if val in (None, "", "None", "null"):
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _parse_instrument_type(raw: str) -> InstrumentType:
    s = raw.strip().upper()
    if s in ("CE", "CALL"):
        return InstrumentType.CE
    if s in ("PE", "PUT"):
        return InstrumentType.PE
    if s in ("FUT", "FUTIDX", "FUTSTK"):
        return InstrumentType.FUT
    if s in ("IDX", "INDEX", "INDICES"):
        return InstrumentType.INDEX
    return InstrumentType.EQ


def _parse_segment(raw: str, inst_type: InstrumentType) -> Segment:
    s = raw.strip().upper()
    if s in ("FNO", "NFO", "BFO", "DERIVATIVES"):
        return Segment.FNO
    if s in ("INDICES", "INDEX") or inst_type == InstrumentType.INDEX:
        return Segment.INDICES
    return Segment.CASH


class InstrumentMaster:
    """Loads Groww instrument.csv dynamically and provides fast contract lookup."""

    def __init__(self, cache_dir: str | Path | None = None) -> None:
        self._by_groww_symbol: dict[str, Instrument] = {}
        self._by_trading_symbol: dict[str, Instrument] = {}
        self._by_token: dict[str, Instrument] = {}
        self._cache_dir = Path(cache_dir) if cache_dir else None
        if self._cache_dir:
            self._cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def count(self) -> int:
        return len(self._by_groww_symbol)

    def register(self, instrument: Instrument) -> None:
        self._by_groww_symbol[instrument.groww_symbol] = instrument
        self._by_trading_symbol[instrument.trading_symbol] = instrument
        if instrument.exchange_token:
            key = f"{instrument.exchange.value}:{instrument.segment.value}:{instrument.exchange_token}"
            self._by_token[key] = instrument

    def register_many(self, instruments: list[Instrument]) -> None:
        for inst in instruments:
            self.register(inst)

    def load_csv_text(self, csv_text: str) -> int:
        reader = csv.DictReader(io.StringIO(csv_text))
        loaded = 0
        for row in reader:
            norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            exchange_str = norm.get("exchange", "NSE").upper()
            exchange = Exchange.BSE if exchange_str == "BSE" else Exchange.NSE
            inst_type = _parse_instrument_type(norm.get("instrument_type", "EQ"))
            segment = _parse_segment(norm.get("segment", "CASH"), inst_type)
            groww_symbol = norm.get("groww_symbol") or ""
            trading_symbol = norm.get("trading_symbol") or groww_symbol
            if not groww_symbol and trading_symbol:
                groww_symbol = f"{exchange.value}-{trading_symbol}"
            if not groww_symbol:
                continue

            inst = Instrument(
                exchange=exchange,
                segment=segment,
                exchange_token=str(norm.get("exchange_token", "")),
                trading_symbol=trading_symbol,
                groww_symbol=groww_symbol,
                name=norm.get("name", ""),
                underlying=(norm.get("underlying_symbol") or norm.get("underlying") or "").upper(),
                instrument_type=inst_type,
                expiry_date=_parse_date(norm.get("expiry_date")),
                strike_price=_parse_float(norm.get("strike_price")),
                lot_size=_parse_int(norm.get("lot_size"), default=1),
                tick_size=_parse_float(norm.get("tick_size")) or 0.05,
                freeze_quantity=_parse_int(norm.get("freeze_quantity"), default=0) or None,
                is_active=True,
                provenance=DataProvenance.LIVE_BROKER_DATA,
            )
            self.register(inst)
            loaded += 1
        logger.info("instrument_master_loaded", count=loaded)
        return loaded

    def load_from_file(self, path: str | Path) -> int:
        return self.load_csv_text(Path(path).read_text(encoding="utf-8"))

    def download_and_cache(self, url: str, cache_filename: str = "instrument.csv") -> int:
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            text = resp.text
        if self._cache_dir:
            (self._cache_dir / cache_filename).write_text(text, encoding="utf-8")
        return self.load_csv_text(text)

    def get_by_groww_symbol(self, groww_symbol: str) -> Instrument | None:
        return self._by_groww_symbol.get(groww_symbol)

    def get_by_trading_symbol(self, trading_symbol: str) -> Instrument | None:
        return self._by_trading_symbol.get(trading_symbol)

    def get_by_token(self, exchange: Exchange, segment: Segment, token: str) -> Instrument | None:
        return self._by_token.get(f"{exchange.value}:{segment.value}:{token}")

    def list_option_expiries(
        self, underlying: str, as_of: date | None = None
    ) -> list[date]:
        target = underlying.upper()
        expiries: set[date] = set()
        for inst in self._by_groww_symbol.values():
            if (
                inst.underlying.upper() == target
                and inst.instrument_type in (InstrumentType.CE, InstrumentType.PE)
                and inst.expiry_date is not None
            ):
                if as_of is None or inst.expiry_date >= as_of:
                    expiries.add(inst.expiry_date)
        return sorted(expiries)

    def list_options(
        self,
        underlying: str,
        expiry_date: date | None = None,
        option_type: OptionType | None = None,
    ) -> list[Instrument]:
        target = underlying.upper()
        result: list[Instrument] = []
        for inst in self._by_groww_symbol.values():
            if inst.underlying.upper() != target:
                continue
            if inst.instrument_type not in (InstrumentType.CE, InstrumentType.PE):
                continue
            if expiry_date is not None and inst.expiry_date != expiry_date:
                continue
            if option_type is not None and inst.instrument_type.value != option_type.value:
                continue
            result.append(inst)
        return sorted(result, key=lambda i: (i.expiry_date or date.max, i.strike_price or 0.0, i.instrument_type.value))

    def detect_strike_interval(self, underlying: str, expiry_date: date | None = None) -> float | None:
        options = self.list_options(underlying, expiry_date=expiry_date, option_type=OptionType.CE)
        strikes = sorted({o.strike_price for o in options if o.strike_price is not None})
        if len(strikes) < 2:
            return None
        diffs = [round(strikes[i + 1] - strikes[i], 4) for i in range(len(strikes) - 1) if strikes[i + 1] > strikes[i]]
        return min(diffs) if diffs else None

    def all_instruments(self) -> list[Instrument]:
        return list(self._by_groww_symbol.values())
