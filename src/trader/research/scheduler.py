"""Research scheduler preventing LLM invocation on every tick."""

from __future__ import annotations

from datetime import datetime

from trader.config import ResearchConfig
from trader.domain.enums import MarketRegime


class ResearchScheduler:
    def __init__(self, config: ResearchConfig) -> None:
        self._config = config
        self._last_run: datetime | None = None
        self._last_regime: MarketRegime | None = None

    def should_run(self, now: datetime, regime: MarketRegime) -> bool:
        if not self._config.enabled:
            return False
        if self._last_run is None:
            return True
        elapsed_min = (now - self._last_run).total_seconds() / 60.0
        if elapsed_min >= self._config.schedule_interval_minutes:
            return True
        if (
            self._last_regime is not None
            and regime != self._last_regime
            and regime != MarketRegime.UNKNOWN
            and elapsed_min >= self._config.min_regime_change_cooldown_minutes
        ):
            return True
        return False

    def mark_executed(self, now: datetime, regime: MarketRegime) -> None:
        self._last_run = now
        self._last_regime = regime

    def reset(self) -> None:
        self._last_run = None
        self._last_regime = None
