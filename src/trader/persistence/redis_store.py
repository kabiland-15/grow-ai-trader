"""Redis hot state store with graceful in-memory fallback for local/test runs."""

from __future__ import annotations

import json
from typing import Any

from trader.logging_setup import get_logger

logger = get_logger(__name__)


class RedisStore:
    def __init__(self, redis_url: str = "redis://localhost:6379/0", enabled: bool = False) -> None:
        self._url = redis_url
        self._enabled = enabled
        self._client: Any = None
        self._memory: dict[str, str] = {}

        if enabled:
            try:
                import redis

                client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2)
                client.ping()
                self._client = client
                logger.info("redis_connected", url=redis_url.split("@")[-1])
            except Exception as exc:
                logger.warning("redis_unavailable_using_memory", error=str(exc))
                self._client = None

    @property
    def is_connected(self) -> bool:
        if self._client is None:
            return False
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        raw = json.dumps(value, default=str)
        if self._client is not None:
            try:
                self._client.set(key, raw, ex=ttl_seconds)
                return
            except Exception as exc:
                logger.warning("redis_set_failed", key=key, error=str(exc))
        self._memory[key] = raw

    def get_json(self, key: str) -> Any | None:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                return json.loads(raw) if raw else None
            except Exception as exc:
                logger.warning("redis_get_failed", key=key, error=str(exc))
        raw = self._memory.get(key)
        return json.loads(raw) if raw else None

    def set_nx(self, key: str, value: str, ttl_seconds: int = 30) -> bool:
        if self._client is not None:
            try:
                return bool(self._client.set(key, value, nx=True, ex=ttl_seconds))
            except Exception as exc:
                logger.warning("redis_setnx_failed", key=key, error=str(exc))
        if key in self._memory:
            return False
        self._memory[key] = value
        return True

    def delete(self, key: str) -> None:
        if self._client is not None:
            try:
                self._client.delete(key)
            except Exception:
                pass
        self._memory.pop(key, None)

    def publish(self, channel: str, message: dict[str, Any]) -> None:
        if self._client is not None:
            try:
                self._client.publish(channel, json.dumps(message, default=str))
            except Exception as exc:
                logger.warning("redis_publish_failed", channel=channel, error=str(exc))
