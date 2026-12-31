"""Intraday Mean Reversion Strategy (VWAP z-score extremes + RSI reversal)."""

from __future__ import annotations

import uuid
from typing import Any

from trader.domain.enums import MarketRegime, SignalAction
from trader.domain.models import Candle, IndicatorSnapshot, StrategySignal
from trader.strategies.base import BaseStrategy


class MeanReversionStrategy(BaseStrategy):
    name = "mean_reversion"
    version = "1.0.0"
    description = "Fades stretched intraday moves back toward VWAP during non-runaway regimes."

    def evaluate(
        self,
        candles: list[Candle],
        indicators: IndicatorSnapshot,
        underlying: str,
        research_context: dict[str, Any] | None = None,
    ) -> StrategySignal | None:
        if not self.enabled or len(candles) < 20:
            return None
        if not self._can_emit(len(candles)):
            return None
        if indicators.rsi_14 is None or indicators.vwap_zscore is None or indicators.atr_14 is None:
            return None

        # Avoid fading strong trend days
        if indicators.regime in (MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN):
            return None

        rsi = indicators.rsi_14
        z = indicators.vwap_zscore
        atr = max(indicators.atr_14, 15.0)
        bar = candles[-1]

        rsi_os = float(self.params.get("rsi_oversold", 30.0))
        rsi_ob = float(self.params.get("rsi_overbought", 70.0))
        z_entry = float(self.params.get("vwap_zscore_entry", 1.8))
        sl_mult = float(self.params.get("atr_stop_multiplier", 1.2))
        tgt_mult = float(self.params.get("atr_target_multiplier", 1.8))

        action: SignalAction | None = None
        reason = ""

        if z <= -z_entry and rsi <= rsi_os and bar.close >= bar.open:
            action = SignalAction.BUY_CE
            reason = (
                f"Oversold mean-reversion bounce: VWAP z-score ({z:.2f}) <= -{z_entry}, "
                f"RSI ({rsi:.1f}) <= {rsi_os}, bullish reversal bar."
            )
        elif z >= z_entry and rsi >= rsi_ob and bar.close <= bar.open:
            action = SignalAction.BUY_PE
            reason = (
                f"Overbought mean-reversion fade: VWAP z-score ({z:.2f}) >= {z_entry}, "
                f"RSI ({rsi:.1f}) >= {rsi_ob}, bearish reversal bar."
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
            confidence=0.58,
            entry_reference_price=bar.close,
            stop_loss_points=round(atr * sl_mult, 2),
            target_points=round(atr * tgt_mult, 2),
            regime=indicators.regime,
            reason=reason,
            indicators={
                "vwap_zscore": round(z, 2),
                "rsi_14": round(rsi, 2),
                "atr_14": round(atr, 2),
            },
        )
