"""Load a real Groww historical session for replay on a chosen trading date."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from trader.config import Settings
from trader.domain.enums import DataProvenance, Exchange, InstrumentType, OptionType, Segment
from trader.domain.models import Candle, Instrument, OptionSnapshot
from trader.logging_setup import get_logger
from trader.market_data.groww_auth import GrowwAuthError
from trader.market_data.groww_client import GrowwClientWrapper
from trader.market_data.historical_fetcher import HistoricalDataFetcher
from trader.market_data.instrument_master import InstrumentMaster
from trader.options.greeks import estimate_greeks_bs, estimate_implied_vol

logger = get_logger(__name__)
IST = ZoneInfo("Asia/Kolkata")

_OPTION_SYMBOL_RE = re.compile(
    r"^(?P<exchange>NSE|BSE)-(?P<underlying>[A-Z0-9]+)-(?P<expiry>\d{2}[A-Za-z]{3}\d{2})-"
    r"(?P<strike>\d+(?:\.\d+)?)-(?P<option_type>CE|PE)$"
)
_DEFAULT_NIFTY_LOT = 75
_MAX_OPTION_CONTRACTS = 24
_STRIKES_EACH_SIDE = 4


class ReplayDataError(RuntimeError):
    """Raised when a historical replay session cannot be built from market data."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _parse_expiry_tag(tag: str) -> date | None:
    try:
        return datetime.strptime(tag.title(), "%d%b%y").date()
    except ValueError:
        return None


def parse_option_groww_symbol(groww_symbol: str) -> dict[str, str | float | date] | None:
    match = _OPTION_SYMBOL_RE.match(groww_symbol.strip())
    if not match:
        return None
    expiry = _parse_expiry_tag(match.group("expiry"))
    if expiry is None:
        return None
    return {
        "exchange": match.group("exchange"),
        "underlying": match.group("underlying"),
        "expiry_date": expiry,
        "strike_price": float(match.group("strike")),
        "option_type": match.group("option_type"),
    }


def _session_bounds(trading_date: str, start_time: str, end_time: str) -> tuple[datetime, datetime]:
    try:
        day = datetime.strptime(trading_date, "%Y-%m-%d")
        start_h, start_m = [int(part) for part in start_time.split(":")[:2]]
        end_h, end_m = [int(part) for part in end_time.split(":")[:2]]
    except ValueError as exc:
        raise ReplayDataError(f"Invalid trading date or session time: {exc}", status_code=400) from exc
    start_dt = day.replace(hour=start_h, minute=start_m, second=0, microsecond=0, tzinfo=IST)
    end_dt = day.replace(hour=end_h, minute=end_m, second=0, microsecond=0, tzinfo=IST)
    if end_dt <= start_dt:
        raise ReplayDataError("Replay end_time must be after start_time.", status_code=400)
    return start_dt, end_dt


def _groww_error_message(exc: Exception) -> str:
    text = str(exc)
    if "Access forbidden" in text or "403" in text:
        return (
            "Groww rejected the historical/backtesting request with HTTP 403 Access forbidden. "
            "The access token can authenticate, but historical candles, expiries, and live quotes "
            "require a paid Groww Trade API plan. Free-trial tokens can place orders and read "
            "profile/margin, but they cannot download historical market data."
        )
    if isinstance(exc, GrowwAuthError):
        return f"Groww authentication failed: {text}"
    return f"Groww historical data request failed: {text}"


def _ensure_index_instrument(master: InstrumentMaster, underlying: str) -> Instrument:
    groww_symbol = f"NSE-{underlying}"
    existing = master.get_by_groww_symbol(groww_symbol)
    if existing:
        return existing
    inst = Instrument(
        exchange=Exchange.NSE,
        segment=Segment.CASH,
        exchange_token=underlying,
        trading_symbol=underlying,
        groww_symbol=groww_symbol,
        name=f"{underlying} Index",
        underlying=underlying,
        instrument_type=InstrumentType.INDEX,
        lot_size=1,
        tick_size=0.05,
        provenance=DataProvenance.LIVE_BROKER_DATA,
    )
    master.register(inst)
    return inst


def _instrument_for_contract(
    master: InstrumentMaster,
    groww_symbol: str,
    parsed: dict[str, str | float | date],
) -> Instrument:
    existing = master.get_by_groww_symbol(groww_symbol)
    if existing:
        return existing
    option_type = OptionType(str(parsed["option_type"]))
    inst = Instrument(
        exchange=Exchange.NSE,
        segment=Segment.FNO,
        exchange_token=groww_symbol,
        trading_symbol=groww_symbol.replace("NSE-", "").replace("-", ""),
        groww_symbol=groww_symbol,
        name=groww_symbol,
        underlying=str(parsed["underlying"]),
        instrument_type=InstrumentType.CE if option_type == OptionType.CE else InstrumentType.PE,
        expiry_date=parsed["expiry_date"] if isinstance(parsed["expiry_date"], date) else None,
        strike_price=float(parsed["strike_price"]),
        lot_size=_DEFAULT_NIFTY_LOT,
        tick_size=0.05,
        provenance=DataProvenance.HISTORICAL_FACT,
    )
    master.register(inst)
    return inst


def _select_nearby_contracts(
    contracts: list[str],
    underlying: str,
    spot_low: float,
    spot_high: float,
) -> list[tuple[str, dict[str, str | float | date]]]:
    parsed_rows: list[tuple[str, dict[str, str | float | date]]] = []
    strikes: set[float] = set()
    for symbol in contracts:
        parsed = parse_option_groww_symbol(symbol)
        if not parsed or str(parsed["underlying"]) != underlying.upper():
            continue
        parsed_rows.append((symbol, parsed))
        strikes.add(float(parsed["strike_price"]))

    if not parsed_rows:
        return []

    ordered_strikes = sorted(strikes)
    diffs = [
        round(ordered_strikes[i + 1] - ordered_strikes[i], 4)
        for i in range(len(ordered_strikes) - 1)
        if ordered_strikes[i + 1] > ordered_strikes[i]
    ]
    step = min(diffs) if diffs else 50.0
    pad = step * _STRIKES_EACH_SIDE
    low = spot_low - pad
    high = spot_high + pad
    nearby = [row for row in parsed_rows if low <= float(row[1]["strike_price"]) <= high]
    if not nearby:
        mid = (spot_low + spot_high) / 2.0
        nearby = sorted(parsed_rows, key=lambda row: abs(float(row[1]["strike_price"]) - mid))

    nearby.sort(key=lambda row: (float(row[1]["strike_price"]), str(row[1]["option_type"])))
    if len(nearby) > _MAX_OPTION_CONTRACTS:
        mid = (spot_low + spot_high) / 2.0
        nearby = sorted(nearby, key=lambda row: abs(float(row[1]["strike_price"]) - mid))[:_MAX_OPTION_CONTRACTS]
        nearby.sort(key=lambda row: (float(row[1]["strike_price"]), str(row[1]["option_type"])))
    return nearby


def _pick_expiry(expiries: list[str], trading_day: date) -> str | None:
    parsed: list[date] = []
    for raw in expiries:
        try:
            parsed.append(datetime.strptime(str(raw)[:10], "%Y-%m-%d").date())
        except ValueError:
            continue
    future = [item for item in sorted(parsed) if item >= trading_day]
    chosen = future[0] if future else (max(parsed) if parsed else None)
    return chosen.isoformat() if chosen else None


def _snapshots_from_option_candles(
    option_candles: list[Candle],
    instrument: Instrument,
    underlying_by_ts: dict[datetime, Candle],
) -> list[OptionSnapshot]:
    snapshots: list[OptionSnapshot] = []
    option_type = OptionType.CE if instrument.instrument_type == InstrumentType.CE else OptionType.PE
    expiry = instrument.expiry_date
    strike = instrument.strike_price
    if expiry is None or strike is None:
        return snapshots

    for candle in option_candles:
        underlying_candle = underlying_by_ts.get(candle.timestamp)
        spot = underlying_candle.close if underlying_candle else None
        dte_days = max(0.25, (expiry - candle.timestamp.date()).days + 0.5)
        t_years = dte_days / 365.0
        iv = 0.15
        if spot:
            iv = estimate_implied_vol(candle.close, spot, strike, t_years, option_type) or 0.15
        greeks = (
            estimate_greeks_bs(spot, strike, t_years, option_type, implied_vol=iv)
            if spot
            else None
        )
        snapshots.append(
            OptionSnapshot(
                timestamp=candle.timestamp,
                underlying=instrument.underlying,
                underlying_price=spot,
                expiry_date=expiry,
                strike_price=strike,
                option_type=option_type,
                groww_symbol=instrument.groww_symbol,
                trading_symbol=instrument.trading_symbol,
                exchange_token=instrument.exchange_token,
                lot_size=instrument.lot_size,
                ltp=candle.close,
                open=candle.open,
                high=candle.high,
                low=candle.low,
                close=candle.close,
                volume=candle.volume,
                open_interest=candle.open_interest,
                greeks=greeks,
                provenance=DataProvenance.HISTORICAL_FACT,
            )
        )
    return snapshots


def load_historical_replay_session(
    *,
    settings: Settings,
    client: GrowwClientWrapper,
    instrument_master: InstrumentMaster,
    cache_dir: str,
    trading_date: str,
    underlying: str = "NIFTY",
    interval: str = "5minute",
    start_time: str = "09:15",
    end_time: str = "15:30",
    repository=None,
) -> tuple[list[Candle], list[OptionSnapshot], InstrumentMaster]:
    """Download Groww historical index + nearby option candles for one session."""
    start_dt, end_dt = _session_bounds(trading_date, start_time, end_time)
    trading_day = start_dt.date()

    if instrument_master.count == 0:
        try:
            instrument_master.download_and_cache(settings.groww_instrument_master_url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("instrument_master_download_failed", error=str(exc))

    master = InstrumentMaster()
    master.register_many(instrument_master.all_instruments())
    _ensure_index_instrument(master, underlying)

    fetcher = HistoricalDataFetcher(client, cache_dir=cache_dir, repository=repository)
    try:
        candles = fetcher.fetch_candles(
            groww_symbol=f"NSE-{underlying}",
            start_dt=start_dt,
            end_dt=end_dt,
            interval=interval,
            exchange=Exchange.NSE,
            segment=Segment.CASH,
        )
    except Exception as exc:
        raise ReplayDataError(_groww_error_message(exc)) from exc

    session_candles = [c for c in candles if start_dt <= c.timestamp <= end_dt]
    if not session_candles:
        raise ReplayDataError(
            f"Groww returned no {underlying} {interval} candles for {trading_date}. "
            "Pick an NSE trading day; weekends and exchange holidays have no session.",
            status_code=404,
        )

    snapshots: list[OptionSnapshot] = []
    try:
        expiries = fetcher.fetch_expiries(underlying, trading_day.year, trading_day.month)
        next_month = (trading_day.replace(day=28) + timedelta(days=8)).replace(day=1)
        if next_month.month != trading_day.month:
            expiries = list(dict.fromkeys(expiries + fetcher.fetch_expiries(underlying, next_month.year, next_month.month)))
        expiry = _pick_expiry(expiries, trading_day)
        contracts = fetcher.fetch_contracts(underlying, expiry) if expiry else []
    except Exception as exc:
        raise ReplayDataError(_groww_error_message(exc)) from exc

    nearby = _select_nearby_contracts(
        contracts,
        underlying=underlying,
        spot_low=min(c.low for c in session_candles),
        spot_high=max(c.high for c in session_candles),
    )
    underlying_by_ts = {c.timestamp: c for c in session_candles}

    for groww_symbol, parsed in nearby:
        instrument = _instrument_for_contract(master, groww_symbol, parsed)
        try:
            option_candles = fetcher.fetch_candles(
                groww_symbol=groww_symbol,
                start_dt=start_dt,
                end_dt=end_dt,
                interval=interval,
                exchange=Exchange.NSE,
                segment=Segment.FNO,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("option_historical_fetch_failed", symbol=groww_symbol, error=str(exc))
            continue
        option_session = [c for c in option_candles if start_dt <= c.timestamp <= end_dt]
        snapshots.extend(_snapshots_from_option_candles(option_session, instrument, underlying_by_ts))

    logger.info(
        "historical_replay_session_loaded",
        trading_date=trading_date,
        underlying=underlying,
        candles=len(session_candles),
        option_snapshots=len(snapshots),
        contracts=len(nearby),
    )
    return session_candles, snapshots, master
