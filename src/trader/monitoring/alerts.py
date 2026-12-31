"""Operator alerting (Webhook + structured critical logging)."""

from __future__ import annotations

from typing import Any

import httpx

from trader.logging_setup import get_logger

logger = get_logger(__name__)


class AlertManager:
    def __init__(self, webhook_url: str = "") -> None:
        self._webhook_url = webhook_url.strip()

    def send(self, severity: str, title: str, message: str, details: dict[str, Any] | None = None) -> bool:
        logger.warning(
            "operator_alert",
            severity=severity,
            title=title,
            message=message,
            details=details or {},
        )
        if not self._webhook_url:
            return False
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.post(
                    self._webhook_url,
                    json={
                        "severity": severity,
                        "title": title,
                        "message": message,
                        "details": details or {},
                    },
                )
            return resp.status_code < 400
        except Exception as exc:
            logger.error("alert_webhook_failed", error=str(exc))
            return False
