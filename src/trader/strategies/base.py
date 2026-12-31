"""Base strategy interface for pluggable NIFTY intraday strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from trader.domain.models import Candle, IndicatorSnapshot, StrategySignal


class BaseStrategy(ABC):
    name: str = "base"
    version: str = "1.0.0"
    description: str = ""

    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params: dict[str, Any] = dict(params or {})
        self.enabled: bool = bool(self.params.get("enabled", True))
        self.version = str(self.params.get("version", self.version))
        self._last_signal_bar: int = -999

    def reset(self) -> None:
        self._last_signal_bar = -999

    def _can_emit(self, bar_index: int) -> bool:
        cooldown = int(self.params.get("cooldown_candles", 3))
        return (bar_index - self._last_signal_bar) >= cooldown

    def _mark_emitted(self, bar_index: int) -> None:
        self._last_signal_bar = bar_index

    @abstractmethod
    def evaluate(
        self,
        candles: list[Candle],
        indicators: IndicatorSnapshot,
        underlying: str,
        research_context: dict[str, Any] | None = None,
    ) -> StrategySignal | None:
        """Evaluate strictly historical data up to indicators.timestamp."""
