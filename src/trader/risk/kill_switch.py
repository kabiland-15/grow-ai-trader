"""Hard global emergency kill switch."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from trader.domain.enums import KillSwitchPolicy
from trader.logging_setup import get_logger

logger = get_logger(__name__)


class KillSwitch:
    """Thread-safe global emergency stop. Blocks new entries immediately."""

    def __init__(self, default_policy: KillSwitchPolicy = KillSwitchPolicy.SQUARE_OFF_ALL) -> None:
        self._lock = threading.RLock()
        self._active = False
        self._policy = default_policy
        self._activated_at: datetime | None = None
        self._activated_by: str | None = None
        self._reason: str = ""
        self._history: list[dict[str, Any]] = []

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def policy(self) -> KillSwitchPolicy:
        with self._lock:
            return self._policy

    def activate(
        self, actor: str, reason: str, policy: KillSwitchPolicy | None = None
    ) -> dict[str, Any]:
        with self._lock:
            self._active = True
            self._policy = policy or self._policy
            self._activated_at = datetime.now(timezone.utc)
            self._activated_by = actor
            self._reason = reason
            event = {
                "event": "ACTIVATED",
                "actor": actor,
                "reason": reason,
                "policy": self._policy.value,
                "timestamp": self._activated_at.isoformat(),
            }
            self._history.append(event)
            logger.critical("kill_switch_activated", action=event["event"], actor=actor, reason=reason, policy=self._policy.value)
            return event

    def reset(self, actor: str, reason: str) -> dict[str, Any]:
        with self._lock:
            self._active = False
            ts = datetime.now(timezone.utc)
            event = {
                "event": "RESET",
                "actor": actor,
                "reason": reason,
                "timestamp": ts.isoformat(),
            }
            self._history.append(event)
            self._activated_at = None
            self._activated_by = None
            self._reason = ""
            logger.warning("kill_switch_reset", action=event["event"], actor=actor, reason=reason)
            return event

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "policy": self._policy.value,
                "activated_at": self._activated_at.isoformat() if self._activated_at else None,
                "activated_by": self._activated_by,
                "reason": self._reason,
                "history": self._history[-20:],
            }
