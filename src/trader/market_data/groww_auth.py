"""Groww API authentication supporting Access Token, API Key+Secret, and TOTP flows."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pyotp

from trader.config import Settings
from trader.logging_setup import get_logger

logger = get_logger(__name__)

GROWW_TOTP_TOKEN_URL = "https://api.groww.in/v1/token/api/access"


class GrowwAuthError(RuntimeError):
    """Raised when Groww authentication fails or credentials are missing."""


class GrowwAuthManager:
    """Thread-safe Groww token manager with expiry tracking and secret-safe logging."""

    def __init__(self, settings: Settings, sdk_cls: Any | None = None) -> None:
        self._settings = settings
        self._sdk_cls = sdk_cls
        self._lock = threading.RLock()
        self._access_token: str | None = settings.groww_access_token or None
        self._expires_at: datetime | None = (
            datetime.now(timezone.utc) + timedelta(hours=12)
            if self._access_token
            else None
        )

    def _resolve_sdk_cls(self) -> Any:
        if self._sdk_cls is not None:
            return self._sdk_cls
        try:
            from growwapi import GrowwAPI

            return GrowwAPI
        except ImportError as exc:
            raise GrowwAuthError(
                "growwapi package is not installed. Install with `pip install growwapi`."
            ) from exc

    def is_token_valid(self) -> bool:
        with self._lock:
            if not self._access_token:
                return False
            if self._expires_at is None:
                return True
            return datetime.now(timezone.utc) < (self._expires_at - timedelta(minutes=5))

    def get_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            if not force_refresh and self.is_token_valid() and self._access_token:
                return self._access_token
            return self.refresh_token()

    def refresh_token(self) -> str:
        mode = self._settings.groww_auth_mode.lower().strip()
        logger.info("groww_auth_refresh_started", auth_mode=mode)

        if mode == "access_token":
            if not self._settings.groww_access_token:
                raise GrowwAuthError("GROWW_ACCESS_TOKEN is not configured.")
            self._access_token = self._settings.groww_access_token
            self._expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
            return self._access_token

        if mode == "api_key_secret":
            if not (self._settings.groww_api_key and self._settings.groww_api_secret):
                raise GrowwAuthError("GROWW_API_KEY and GROWW_API_SECRET are required.")
            sdk_cls = self._resolve_sdk_cls()
            token = sdk_cls.get_access_token(
                api_key=self._settings.groww_api_key,
                secret=self._settings.groww_api_secret,
            )
            if not token:
                raise GrowwAuthError("Groww returned an empty access token.")
            self._access_token = str(token)
            self._expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
            logger.info("groww_auth_refresh_succeeded", auth_mode=mode)
            return self._access_token

        if mode == "totp":
            if not (self._settings.groww_api_key and self._settings.groww_totp_secret):
                raise GrowwAuthError("GROWW_API_KEY and GROWW_TOTP_SECRET are required.")
            totp_code = pyotp.TOTP(self._settings.groww_totp_secret).now()
            sdk_cls = self._resolve_sdk_cls()
            if hasattr(sdk_cls, "get_access_token"):
                try:
                    token = sdk_cls.get_access_token(
                        api_key=self._settings.groww_api_key, totp=totp_code
                    )
                    if token:
                        self._access_token = str(token)
                        self._expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
                        logger.info("groww_auth_refresh_succeeded", auth_mode=mode)
                        return self._access_token
                except TypeError:
                    # Fallback to documented REST endpoint if SDK signature differs
                    pass

            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    GROWW_TOTP_TOKEN_URL,
                    headers={
                        "Authorization": f"Bearer {self._settings.groww_api_key}",
                        "X-API-VERSION": "1.0",
                        "Content-Type": "application/json",
                    },
                    json={"key_type": "totp", "totp": totp_code},
                )
            if resp.status_code >= 400:
                raise GrowwAuthError(f"Groww TOTP token request failed with HTTP {resp.status_code}")
            payload = resp.json()
            token = payload.get("token") or payload.get("payload", {}).get("access_token")
            if not token:
                raise GrowwAuthError("Groww TOTP response missing access token field.")
            self._access_token = str(token)
            self._expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
            logger.info("groww_auth_refresh_succeeded", auth_mode=mode)
            return self._access_token

        raise GrowwAuthError(f"Unsupported GROWW_AUTH_MODE: {mode}")

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "auth_mode": self._settings.groww_auth_mode,
                "credentials_configured": self._settings.has_groww_credentials(),
                "token_valid": self.is_token_valid(),
                "expires_at": self._expires_at.isoformat() if self._expires_at else None,
            }


class RateLimiter:
    """Simple token-bucket rate limiter enforcing OPS limits (default <= 5 OPS)."""

    def __init__(self, ops_per_second: float = 5.0) -> None:
        self._min_interval = 1.0 / max(ops_per_second, 0.1)
        self._last_call = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
