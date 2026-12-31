"""Strategy registry and unified StrategyEngine."""

from __future__ import annotations

from typing import Any

from trader.domain.models import Candle, IndicatorSnapshot, StrategySignal
from trader.strategies.base import BaseStrategy
from trader.strategies.breakout import BreakoutStrategy
from trader.strategies.mean_reversion import MeanReversionStrategy
from trader.strategies.trend_following import TrendFollowingStrategy

STRATEGY_CLASSES: dict[str, type[BaseStrategy]] = {
    "trend_following": TrendFollowingStrategy,
    "breakout": BreakoutStrategy,
    "mean_reversion": MeanReversionStrategy,
}


def build_strategies(configs: dict[str, dict[str, Any]]) -> list[BaseStrategy]:
    strategies: list[BaseStrategy] = []
    for name, cls in STRATEGY_CLASSES.items():
        cfg = configs.get(name, {"enabled": True})
        strategies.append(cls(params=cfg))
    return strategies


class StrategyEngine:
    """Runs all registered quantitative strategies identically in replay, paper, and live."""

    def __init__(self, strategies: list[BaseStrategy]) -> None:
        self._strategies: dict[str, BaseStrategy] = {s.name: s for s in strategies}

    def list_strategies(self) -> list[dict[str, Any]]:
        return [
            {
                "name": s.name,
                "version": s.version,
                "description": s.description,
                "enabled": s.enabled,
                "params": s.params,
            }
            for s in self._strategies.values()
        ]

    def set_enabled(self, name: str, enabled: bool) -> bool:
        strat = self._strategies.get(name)
        if strat is None:
            return False
        strat.enabled = enabled
        strat.params["enabled"] = enabled
        return True

    def update_params(self, name: str, updates: dict[str, Any]) -> bool:
        strat = self._strategies.get(name)
        if strat is None:
            return False
        strat.params.update(updates)
        if "enabled" in updates:
            strat.enabled = bool(updates["enabled"])
        return True

    def reset(self) -> None:
        for s in self._strategies.values():
            s.reset()

    def evaluate_all(
        self,
        candles: list[Candle],
        indicators: IndicatorSnapshot,
        underlying: str,
        research_context: dict[str, Any] | None = None,
        only_strategy: str | None = None,
    ) -> list[StrategySignal]:
        signals: list[StrategySignal] = []
        for name, strat in self._strategies.items():
            if only_strategy and name != only_strategy:
                continue
            if not strat.enabled:
                continue
            sig = strat.evaluate(candles, indicators, underlying, research_context=research_context)
            if sig is not None:
                signals.append(sig)
        return signals
