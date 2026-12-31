"""Technical indicators & market regime classification computed strictly from closed candles."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from trader.domain.enums import MarketRegime
from trader.domain.models import Candle, IndicatorSnapshot


def _ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False, min_periods=span).mean()


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.where(avg_loss > 0, 100.0).where((avg_gain > 0) | (avg_loss > 0), 50.0)


def _safe_float(val: object) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if math.isnan(f) or math.isinf(f) else f
    except (TypeError, ValueError):
        return None


def classify_regime(
    close: float,
    ema_9: float | None,
    ema_21: float | None,
    atr_14: float | None,
    realized_vol: float | None,
    rsi_14: float | None,
    is_expiry_day: bool = False,
) -> MarketRegime:
    if ema_9 is None or ema_21 is None or close <= 0:
        return MarketRegime.UNKNOWN
    if realized_vol is not None and realized_vol > 0.35:
        return MarketRegime.HIGH_VOLATILITY
    if is_expiry_day and rsi_14 is not None and 42 <= rsi_14 <= 58:
        return MarketRegime.EXPIRY_CHOP

    spread_pct = (ema_9 - ema_21) / close
    atr_pct = (atr_14 / close) if atr_14 else 0.0

    if spread_pct > 0.0008 and close > ema_9:
        return MarketRegime.TRENDING_UP
    if spread_pct < -0.0008 and close < ema_9:
        return MarketRegime.TRENDING_DOWN
    if atr_pct > 0 and atr_pct < 0.0012:
        return MarketRegime.LOW_VOLATILITY
    return MarketRegime.RANGING


class IndicatorEngine:
    """Computes EMA 9/21, intraday VWAP, RSI 14, MACD, ATR 14, volume, volatility, and OI change."""

    def compute_dataframe(self, candles: list[Candle]) -> pd.DataFrame:
        if not candles:
            return pd.DataFrame()

        df = pd.DataFrame(
            [
                {
                    "timestamp": c.timestamp,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                    "open_interest": c.open_interest if c.open_interest is not None else np.nan,
                }
                for c in candles
            ]
        )
        df = df.sort_values("timestamp").reset_index(drop=True)
        df["date"] = df["timestamp"].dt.date

        close = df["close"]
        high = df["high"]
        low = df["low"]
        vol = df["volume"].astype(float)

        df["ema_9"] = _ema(close, 9)
        df["ema_21"] = _ema(close, 21)

        # Intraday session-reset VWAP (falls back to equal-weighted typical price when index volume is 0)
        typical = (high + low + close) / 3.0
        eff_vol = vol.where(vol > 0, 1.0)
        cum_pv = (typical * eff_vol).groupby(df["date"]).cumsum()
        cum_v = eff_vol.groupby(df["date"]).cumsum()
        df["vwap"] = cum_pv / cum_v.replace(0.0, np.nan)
        df["vwap_diff"] = close - df["vwap"]
        df["vwap_std"] = df["vwap_diff"].groupby(df["date"]).expanding(min_periods=2).std().reset_index(level=0, drop=True)
        df["vwap_zscore"] = df["vwap_diff"] / df["vwap_std"].replace(0.0, np.nan)

        df["rsi_14"] = _rsi(close, 14)

        ema_12 = _ema(close, 12)
        ema_26 = _ema(close, 26)
        df["macd"] = ema_12 - ema_26
        df["macd_signal"] = df["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
        df["macd_hist"] = df["macd"] - df["macd_signal"]

        prev_close = close.shift(1)
        tr = pd.concat(
            [
                (high - low).abs(),
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        df["atr_14"] = tr.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()

        df["volume_sma_20"] = vol.rolling(20, min_periods=3).mean()
        df["volume_ratio"] = vol / df["volume_sma_20"].replace(0.0, np.nan)

        log_ret = np.log(close / prev_close.replace(0.0, np.nan))
        # Annualized intraday realized volatility (~75 5-min bars/day * 252 trading days)
        df["realized_volatility"] = log_ret.rolling(20, min_periods=5).std() * math.sqrt(75 * 252)

        df["oi_change"] = df["open_interest"].diff()
        df["oi_change_pct"] = (df["oi_change"] / df["open_interest"].shift(1).replace(0.0, np.nan)) * 100.0

        # Prior rolling highs/lows (shifted by 1 to avoid including current bar in breakout range)
        df["rolling_high"] = high.shift(1).rolling(12, min_periods=5).max()
        df["rolling_low"] = low.shift(1).rolling(12, min_periods=5).min()
        return df

    def compute_snapshot(
        self, candles: list[Candle], is_expiry_day: bool = False
    ) -> IndicatorSnapshot | None:
        if not candles:
            return None
        df = self.compute_dataframe(candles)
        last = df.iloc[-1]
        c_last = candles[-1]

        ema_9 = _safe_float(last["ema_9"])
        ema_21 = _safe_float(last["ema_21"])
        atr_14 = _safe_float(last["atr_14"])
        realized_vol = _safe_float(last["realized_volatility"])
        rsi_14 = _safe_float(last["rsi_14"])
        oi_raw = _safe_float(last["open_interest"])
        oi_chg = _safe_float(last["oi_change"])

        regime = classify_regime(
            close=c_last.close,
            ema_9=ema_9,
            ema_21=ema_21,
            atr_14=atr_14,
            realized_vol=realized_vol,
            rsi_14=rsi_14,
            is_expiry_day=is_expiry_day,
        )

        return IndicatorSnapshot(
            timestamp=c_last.timestamp,
            symbol=c_last.symbol,
            interval=c_last.interval,
            close=c_last.close,
            ema_9=ema_9,
            ema_21=ema_21,
            vwap=_safe_float(last["vwap"]),
            vwap_std=_safe_float(last["vwap_std"]),
            vwap_zscore=_safe_float(last["vwap_zscore"]),
            rsi_14=rsi_14,
            macd=_safe_float(last["macd"]),
            macd_signal=_safe_float(last["macd_signal"]),
            macd_hist=_safe_float(last["macd_hist"]),
            atr_14=atr_14,
            volume=c_last.volume,
            volume_sma_20=_safe_float(last["volume_sma_20"]),
            volume_ratio=_safe_float(last["volume_ratio"]),
            realized_volatility=realized_vol,
            open_interest=int(oi_raw) if oi_raw is not None else None,
            oi_change=int(oi_chg) if oi_chg is not None else None,
            oi_change_pct=_safe_float(last["oi_change_pct"]),
            rolling_high=_safe_float(last["rolling_high"]),
            rolling_low=_safe_float(last["rolling_low"]),
            regime=regime,
            candle_count=len(candles),
        )
