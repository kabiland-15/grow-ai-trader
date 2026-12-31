"""Simulated and system clocks ensuring zero clock leakage in replay mode."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class Clock(Protocol):
    def now(self) -> datetime:
        """Return current timezone-aware timestamp (IST)."""
        ...

    @property
    def is_simulated(self) -> bool:
        ...


class SystemClock:
    """Real wall-clock time in IST for LIVE_PAPER and LIVE_AUTO modes."""

    def __init__(self, tz: ZoneInfo = IST) -> None:
        self._tz = tz

    def now(self) -> datetime:
        return datetime.now(timezone.utc).astimezone(self._tz)

    @property
    def is_simulated(self) -> bool:
        return False


class ReplayClock:
    """Deterministic simulated clock advanced exclusively by the replay engine."""

    def __init__(self, initial_time: datetime, tz: ZoneInfo = IST) -> None:
        self._tz = tz
        self._current = self._normalize(initial_time)

    def _normalize(self, dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=self._tz)
        return dt.astimezone(self._tz)

    def now(self) -> datetime:
        return self._current

    def advance_to(self, target_time: datetime) -> datetime:
        normalized = self._normalize(target_time)
        if normalized < self._current:
            raise ValueError(
                f"ReplayClock cannot move backward from {self._current.isoformat()} "
                f"to {normalized.isoformat()}"
            )
        self._current = normalized
        return self._current

    def reset(self, initial_time: datetime) -> datetime:
        self._current = self._normalize(initial_time)
        return self._current

    @property
    def is_simulated(self) -> bool:
        return True
