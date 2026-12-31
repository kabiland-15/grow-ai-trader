"""Intraday Trend Following Strategy (EMA 9/21 + VWAP + RSI confirmation)."""

from __future__ import annotations

import uuid
from typing import Any

from trader.domain.enums import MarketRegime, SignalAction
from trader.domain.models import Candle, IndicatorSnapshot, StrategySignal
from trader.strategies.base import BaseStrategy


class TrendFollowingStrategy(BaseStrategy):
    name = "trend_following"
    version = "1.0.0"
    description = "Long CE/PE aligned with EMA 9/21 trend, intraday VWAP, and RSI momentum."

    def evaluate(
        self,
        candles: list[Candle],
        indicators: IndicatorSnapshot,
        underlying: str,
        research_context: dict[str, Any] | None = None,
    ) -> StrategySignal | None:
        if not self.enabled or len(candles) < 22:
            return None
        if not self._can_emit(len(candles)):
            return None
        if (
            indicators.ema_9 is None
            or indicators.ema_21 is None
            or indicators.rsi_14 is None
            or indicators.atr_14 is None
            or indicators.vwap is None
        ):
            return None

        close = indicators.close
        ema9 = indicators.ema_9
        ema21 = indicators.ema_21
        rsi = indicators.rsi_14
        atr = max(indicators.atr_14, 15.0)
        vwap = indicators.vwap

        rsi_min_bull = float(self.params.get("rsi_min_bullish", 52.0))
        rsi_max_bull = float(self.params.get("rsi_max_bullish", 78.0))
        rsi_max_bear = float(self.params.get("rsi_max_bearish", 48.0))
        rsi_min_bear = float(self.params.get("rsi_min_bearish", 22.0))
        sl_mult = float(self.params.get("atr_stop_multiplier", 1.5))
        tgt_mult = float(self.params.get("atr_target_multiplier", 2.5))
        req_vwap = bool(self.params.get("require_vwap_alignment", True))
        min_slope = float(self.params.get("min_adx_like_slope", 0.0002))

        ema_spread = (ema9 - ema21) / close
        macd_hist = indicators.macd_hist if indicators.macd_hist is not None else 0.0

        bull_vwap = (close >= vwap) if req_vwap else True
        bear_vwap = (close <= vwap) if req_vwap else True

        action: SignalAction | None = None
        reason = ""
        conf = 0.55

        if ema_spread > min_slope and rsi_min_bull <= rsi <= rsi_max_bull and bull_vwap and macd_hist >= 0:
            action = SignalAction.BUY_CE
            conf = min(0.85, 0.55 + abs(ema_spread) * 80.0 + (0.05 if indicators.regime == MarketRegime.TRENDING_UP else 0.0))
            reason = (
                f"Bullish trend: EMA9 ({ema9:.1f}) > EMA21 ({ema21:.1f}), "
                f"close ({close:.1f}) >= VWAP ({vwap:.1f}), RSI {rsi:.1f}, MACD hist {macd_hist:.2f}."
            )
        elif ema_spread < -min_slope and rsi_min_bear <= rsi <= rsi_max_bear and bear_vwap and macd_hist <= 0:
            action = SignalAction.BUY_PE
            conf = min(0.85, 0.55 + abs(ema_spread) * 80.0 + (0.05 if indicators.regime == MarketRegime.TRENDING_DOWN else 0.0))
            reason = (
                f"Bearish trend: EMA9 ({ema9:.1f}) < EMA21 ({ema21:.1f}), "
                f"close ({close:.1f}) <= VWAP ({vwap:.1f}), RSI {rsi:.1f}, MACD hist {macd_hist:.2f}."
            )

        if action is None:
            return None

        self._mark_emitted(len(candles))
        return StrategySignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            strategy_name=self.name,
            strategy_version=self.version,
            timestamp=indicators.timestamp,
            underlying=underlying,
            action=action,
            confidence=round(conf, 3),
            entry_reference_price=close,
            stop_loss_points=round(atr * sl_mult, 2),
            target_points=round(atr * tgt_mult, 2),
            regime=indicators.regime,
            reason=reason,
            indicators={
                "ema_9": round(ema9, 2),
                "ema_21": round(ema21, 2),
                "vwap": round(vwap, 2),
                "rsi_14": round(rsi, 2),
                "atr_14": round(atr, 2),
                "macd_hist": round(macd_hist, 2),
            },
        )
