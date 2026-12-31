"""Intraday Breakout Strategy (prior range breakout with ATR & volume expansion)."""

from __future__ import annotations

import uuid
from typing import Any

from trader.domain.enums import SignalAction
from trader.domain.models import Candle, IndicatorSnapshot, StrategySignal
from trader.strategies.base import BaseStrategy


class BreakoutStrategy(BaseStrategy):
    name = "breakout"
    version = "1.0.0"
    description = "Captures breakouts beyond prior rolling range with ATR and volume confirmation."

    def evaluate(
        self,
        candles: list[Candle],
        indicators: IndicatorSnapshot,
        underlying: str,
        research_context: dict[str, Any] | None = None,
    ) -> StrategySignal | None:
        lookback = int(self.params.get("lookback_candles", 12))
        if not self.enabled or len(candles) <= lookback + 1:
            return None
        if not self._can_emit(len(candles)):
            return None
        if indicators.atr_14 is None or indicators.rolling_high is None or indicators.rolling_low is None:
            return None

        bar = candles[-1]
        atr = max(indicators.atr_14, 15.0)
        vol_mult = float(self.params.get("volume_multiplier", 1.3))
        sl_mult = float(self.params.get("atr_stop_multiplier", 1.2))
        tgt_mult = float(self.params.get("atr_target_multiplier", 2.4))
        min_range_atr = float(self.params.get("min_range_atr_ratio", 0.8))

        bar_range = bar.high - bar.low
        if bar_range < atr * min_range_atr:
            return None

        # Respect index data where volume can be zero
        has_volume = indicators.volume_ratio is not None and indicators.volume > 0
        vol_ok = (indicators.volume_ratio >= vol_mult) if has_volume else True
        if not vol_ok:
            return None

        prior_high = indicators.rolling_high
        prior_low = indicators.rolling_low

        action: SignalAction | None = None
        reason = ""
        conf = 0.60

        if bar.close > prior_high and bar.close > bar.open:
            action = SignalAction.BUY_CE
            reason = (
                f"Upside breakout: close ({bar.close:.1f}) > prior {lookback}-bar high ({prior_high:.1f}), "
                f"range {bar_range:.1f} vs ATR {atr:.1f}."
            )
            if has_volume and indicators.volume_ratio:
                conf = min(0.85, 0.58 + (indicators.volume_ratio - 1.0) * 0.1)
        elif bar.close < prior_low and bar.close < bar.open:
            action = SignalAction.BUY_PE
            reason = (
                f"Downside breakout: close ({bar.close:.1f}) < prior {lookback}-bar low ({prior_low:.1f}), "
                f"range {bar_range:.1f} vs ATR {atr:.1f}."
            )
            if has_volume and indicators.volume_ratio:
                conf = min(0.85, 0.58 + (indicators.volume_ratio - 1.0) * 0.1)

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
            entry_reference_price=bar.close,
            stop_loss_points=round(atr * sl_mult, 2),
            target_points=round(atr * tgt_mult, 2),
            regime=indicators.regime,
            reason=reason,
            indicators={
                "rolling_high": round(prior_high, 2),
                "rolling_low": round(prior_low, 2),
                "atr_14": round(atr, 2),
                "volume_ratio": round(indicators.volume_ratio, 2) if indicators.volume_ratio else None,
            },
        )
