"""Account-level position & order reconciliation between local state and broker."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from trader.domain.models import Position
from trader.domain.protocols import ExecutionAdapter
from trader.logging_setup import get_logger
from trader.risk.engine import RiskEngine

logger = get_logger(__name__)


@dataclass
class ReconciliationResult:
    ok: bool
    timestamp: datetime
    discrepancies: list[str] = field(default_factory=list)
    local_count: int = 0
    broker_count: int = 0
    broker_positions: list[Position] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "timestamp": self.timestamp.isoformat(),
            "discrepancies": self.discrepancies,
            "local_count": self.local_count,
            "broker_count": self.broker_count,
        }


class BrokerReconciler:
    """Compares local positions with broker-confirmed positions (broker is always truth)."""

    def __init__(self, risk_engine: RiskEngine) -> None:
        self._risk = risk_engine
        self.last_result: ReconciliationResult | None = None

    def reconcile(
        self, local_positions: list[Position], adapter: ExecutionAdapter
    ) -> ReconciliationResult:
        now = datetime.now(timezone.utc)
        discrepancies: list[str] = []

        try:
            broker_positions = [p for p in adapter.get_positions() if p.is_open and p.quantity != 0]
        except Exception as exc:
            msg = f"Failed to fetch broker positions: {exc}"
            discrepancies.append(msg)
            self._risk.set_reconciliation_status(False)
            result = ReconciliationResult(
                ok=False,
                timestamp=now,
                discrepancies=discrepancies,
                local_count=len([p for p in local_positions if p.is_open]),
                broker_count=0,
            )
            self.last_result = result
            logger.error("reconciliation_failed", error=str(exc))
            return result

        local_open = {p.trading_symbol: p for p in local_positions if p.is_open and p.quantity != 0}
        broker_open = {p.trading_symbol: p for p in broker_positions}

        all_symbols = sorted(set(local_open.keys()) | set(broker_open.keys()))
        for sym in all_symbols:
            lp = local_open.get(sym)
            bp = broker_open.get(sym)
            if lp and not bp:
                discrepancies.append(f"{sym}: open locally (qty {lp.quantity}) but absent at broker.")
            elif bp and not lp:
                discrepancies.append(f"{sym}: open at broker (qty {bp.quantity}) but missing locally.")
            elif lp and bp and lp.quantity != bp.quantity:
                discrepancies.append(
                    f"{sym}: quantity mismatch (local {lp.quantity} vs broker {bp.quantity})."
                )

        ok = len(discrepancies) == 0
        self._risk.set_reconciliation_status(ok)
        result = ReconciliationResult(
            ok=ok,
            timestamp=now,
            discrepancies=discrepancies,
            local_count=len(local_open),
            broker_count=len(broker_open),
            broker_positions=broker_positions,
        )
        self.last_result = result
        if not ok:
            logger.warning("reconciliation_mismatch", discrepancies=discrepancies)
        return result
