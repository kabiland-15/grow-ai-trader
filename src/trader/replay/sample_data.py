"""Deterministic synthetic NIFTY F&O session generator strictly tagged SYNTHETIC_SAMPLE.

Used ONLY for offline tests, demos, and pipeline verification when no live Groww
historical credentials are supplied. Never presented as real market history.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from trader.domain.enums import DataProvenance, Exchange, InstrumentType, OptionType, Segment
from trader.domain.models import Candle, Instrument, OptionSnapshot
from trader.market_data.historical_fetcher import INTERVAL_MINUTES
from trader.market_data.instrument_master import InstrumentMaster
from trader.options.greeks import estimate_greeks_bs

IST = ZoneInfo("Asia/Kolkata")


def generate_synthetic_session(
    trading_date: str = "2025-11-20",
    underlying: str = "NIFTY",
    interval: str = "5minute",
    base_spot: float = 24500.0,
    lot_size: int = 75,
    strike_step: float = 50.0,
    num_strikes_each_side: int = 4,
    scenario: str = "trend_and_reversal",
    seed: int = 42,
) -> tuple[list[Candle], list[OptionSnapshot], InstrumentMaster]:
    """Generate a reproducible intraday session with clearly labeled SYNTHETIC_SAMPLE provenance."""
    import random

    rng = random.Random(seed)
    base_dt = datetime.strptime(trading_date, "%Y-%m-%d").replace(tzinfo=IST)
    session_open = base_dt.replace(hour=9, minute=15, second=0, microsecond=0)
    session_close = base_dt.replace(hour=15, minute=30, second=0, microsecond=0)
    minutes = INTERVAL_MINUTES.get(interval, 5)

    # Nearest Thursday expiry relative to trading_date
    cur_date = base_dt.date()
    days_ahead = (3 - cur_date.weekday()) % 7
    expiry_date = cur_date + timedelta(days=days_ahead)
    exp_tag = expiry_date.strftime("%d%b%y")

    master = InstrumentMaster()
    master.register(
        Instrument(
            exchange=Exchange.NSE,
            segment=Segment.INDICES,
            exchange_token="NIFTY 50",
            trading_symbol=underlying,
            groww_symbol=f"NSE-{underlying}",
            name=f"{underlying} 50 Index",
            underlying=underlying,
            instrument_type=InstrumentType.INDEX,
            lot_size=1,
            tick_size=0.05,
            provenance=DataProvenance.SYNTHETIC_SAMPLE,
        )
    )

    center_strike = round(base_spot / strike_step) * strike_step
    strikes = [center_strike + i * strike_step for i in range(-num_strikes_each_side, num_strikes_each_side + 1)]
    token_seq = 50000
    for strike in strikes:
        for opt_type in (OptionType.CE, OptionType.PE):
            token_seq += 1
            sym = f"{underlying}{exp_tag.upper()}{int(strike)}{opt_type.value}"
            groww_sym = f"NSE-{underlying}-{exp_tag}-{int(strike)}-{opt_type.value}"
            master.register(
                Instrument(
                    exchange=Exchange.NSE,
                    segment=Segment.FNO,
                    exchange_token=str(token_seq),
                    trading_symbol=sym,
                    groww_symbol=groww_sym,
                    name=sym,
                    underlying=underlying,
                    instrument_type=InstrumentType.CE if opt_type == OptionType.CE else InstrumentType.PE,
                    expiry_date=expiry_date,
                    strike_price=strike,
                    lot_size=lot_size,
                    tick_size=0.05,
                    provenance=DataProvenance.SYNTHETIC_SAMPLE,
                )
            )

    candles: list[Candle] = []
    snapshots: list[OptionSnapshot] = []
    cur = session_open
    price = base_spot
    bar_idx = 0
    total_bars = int((session_close - session_open).total_seconds() // (minutes * 60))

    while cur < session_close:
        frac = bar_idx / max(total_bars, 1)
        if scenario == "trend_up":
            drift = 4.5
        elif scenario == "trend_down":
            drift = -4.5
        elif scenario == "ranging":
            drift = math.sin(frac * math.pi * 6.0) * 6.0
        else:
            # Trend up morning, pullback midday, rally/fade afternoon
            if frac < 0.45:
                drift = 5.5
            elif frac < 0.72:
                drift = -7.0
            else:
                drift = 3.5

        shock = rng.uniform(-11.0, 11.0)
        o = round(price, 2)
        c = round(o + drift + shock, 2)
        h = round(max(o, c) + rng.uniform(3.0, 16.0), 2)
        l = round(min(o, c) - rng.uniform(3.0, 16.0), 2)
        vol = int(rng.uniform(45_000, 180_000) * (1.5 if abs(c - o) > 15 else 1.0))

        candles.append(
            Candle(
                symbol=f"NSE-{underlying}",
                exchange=Exchange.NSE,
                segment=Segment.INDICES,
                interval=interval,
                timestamp=cur,
                close_timestamp=cur + timedelta(minutes=minutes),
                open=o,
                high=h,
                low=l,
                close=c,
                volume=vol,
                open_interest=None,
                is_closed=True,
                provenance=DataProvenance.SYNTHETIC_SAMPLE,
            )
        )

        # Build coherent point-in-time option premiums around spot
        dte_days = max(0.35, (expiry_date - cur.date()).days + (1.0 - frac * 0.6))
        t_years = dte_days / 365.0
        iv = 0.14 + abs(drift) * 0.002

        for strike in strikes:
            for opt_type in (OptionType.CE, OptionType.PE):
                groww_sym = f"NSE-{underlying}-{exp_tag}-{int(strike)}-{opt_type.value}"
                inst = master.get_by_groww_symbol(groww_sym)
                if not inst:
                    continue
                intrinsic_c = max(0.0, c - strike) if opt_type == OptionType.CE else max(0.0, strike - c)
                intrinsic_h = max(0.0, h - strike) if opt_type == OptionType.CE else max(0.0, strike - l)
                intrinsic_l = max(0.0, l - strike) if opt_type == OptionType.CE else max(0.0, strike - h)
                dist = abs(strike - c)
                time_val = max(4.0, 130.0 * math.sqrt(dte_days / 5.0) * math.exp(-dist / 280.0))

                opt_close = round(max(1.5, intrinsic_c + time_val), 2)
                opt_high = round(max(opt_close, intrinsic_h + time_val * 1.02), 2)
                opt_low = round(max(1.0, min(opt_close, intrinsic_l + time_val * 0.98)), 2)
                opt_vol = int(max(500, 12_000 * math.exp(-dist / 250.0) + rng.uniform(0, 3000)))
                opt_oi = int(max(15_000, 650_000 * math.exp(-dist / 300.0) + bar_idx * 1200))
                spread = round(max(0.10, opt_close * 0.005), 2)

                snapshots.append(
                    OptionSnapshot(
                        timestamp=cur,
                        underlying=underlying,
                        underlying_price=c,
                        expiry_date=expiry_date,
                        strike_price=strike,
                        option_type=opt_type,
                        groww_symbol=groww_sym,
                        trading_symbol=inst.trading_symbol,
                        exchange_token=inst.exchange_token,
                        lot_size=lot_size,
                        ltp=opt_close,
                        open=opt_close,
                        high=opt_high,
                        low=opt_low,
                        close=opt_close,
                        bid=round(max(0.05, opt_close - spread / 2), 2),
                        ask=round(opt_close + spread / 2, 2),
                        volume=opt_vol,
                        open_interest=opt_oi,
                        greeks=estimate_greeks_bs(c, strike, t_years, opt_type, implied_vol=iv),
                        provenance=DataProvenance.SYNTHETIC_SAMPLE,
                    )
                )

        price = c
        cur += timedelta(minutes=minutes)
        bar_idx += 1

    return candles, snapshots, master


def generate_multi_day_dataset(
    start_date: str = "2025-11-03",
    num_days: int = 12,
    underlying: str = "NIFTY",
    interval: str = "5minute",
    base_spot: float = 24400.0,
    seed: int = 101,
) -> tuple[list[Candle], list[OptionSnapshot], InstrumentMaster]:
    """Generate multiple weekday sessions for backtesting & walk-forward testing."""
    cur = datetime.strptime(start_date, "%Y-%m-%d").date()
    all_candles: list[Candle] = []
    all_snaps: list[OptionSnapshot] = []
    master = InstrumentMaster()
    scenarios = ["trend_up", "trend_down", "ranging", "trend_and_reversal"]
    spot = base_spot
    produced = 0
    while produced < num_days:
        if cur.weekday() < 5:
            sc = scenarios[produced % len(scenarios)]
            c_day, s_day, m_day = generate_synthetic_session(
                trading_date=cur.isoformat(),
                underlying=underlying,
                interval=interval,
                base_spot=spot,
                scenario=sc,
                seed=seed + produced,
            )
            all_candles.extend(c_day)
            all_snaps.extend(s_day)
            master.register_many(m_day.all_instruments())
            if c_day:
                spot = c_day[-1].close
            produced += 1
        cur += timedelta(days=1)
    return all_candles, all_snaps, master
