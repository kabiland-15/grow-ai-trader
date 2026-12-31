"""System health aggregation across DB, Redis, Groww, Research, and Risk."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def build_health_report(
    db_ok: bool,
    redis_connected: bool,
    redis_enabled: bool,
    mode: str,
    live_auto_enabled: bool,
    kill_switch_active: bool,
    reconciliation_ok: bool,
    broker_status: dict[str, Any],
    research_status: dict[str, Any],
    replay_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    overall = "HEALTHY"
    if kill_switch_active or not reconciliation_ok:
        overall = "DEGRADED_TRADING_HALTED"
    elif not db_ok:
        overall = "UNHEALTHY"

    return {
        "status": overall,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "live_auto_enabled": live_auto_enabled,
        "components": {
            "database": {"status": "UP" if db_ok else "DOWN"},
            "redis": {
                "status": "UP" if redis_connected else ("FALLBACK_MEMORY" if not redis_enabled else "DOWN"),
                "enabled": redis_enabled,
            },
            "broker": broker_status,
            "research": research_status,
            "risk": {
                "kill_switch_active": kill_switch_active,
                "reconciliation_ok": reconciliation_ok,
            },
            "replay": replay_status,
        },
    }
