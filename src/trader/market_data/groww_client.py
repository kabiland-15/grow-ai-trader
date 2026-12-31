"""Thin wrapper around the official Groww Python SDK (`growwapi`) with rate limiting."""

from __future__ import annotations

from typing import Any

from trader.config import Settings
from trader.logging_setup import get_logger
from trader.market_data.groww_auth import GrowwAuthManager, RateLimiter

logger = get_logger(__name__)


class GrowwClientWrapper:
    """Encapsulates GrowwAPI SDK calls with lazy initialization and OPS throttling."""

    def __init__(
        self,
        settings: Settings,
        auth_manager: GrowwAuthManager | None = None,
        sdk_instance: Any | None = None,
    ) -> None:
        self._settings = settings
        self.auth = auth_manager or GrowwAuthManager(settings)
        self._sdk = sdk_instance
        self._rate_limiter = RateLimiter(ops_per_second=float(settings.groww_rate_limit_ops))

    @property
    def sdk(self) -> Any:
        if self._sdk is None:
            from growwapi import GrowwAPI

            token = self.auth.get_token()
            self._sdk = GrowwAPI(token)
        return self._sdk

    def get_expiries(
        self, exchange: str, underlying_symbol: str, year: int, month: int
    ) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_expiries(
            exchange=exchange,
            underlying_symbol=underlying_symbol,
            year=year,
            month=month,
        )

    def get_contracts(
        self, exchange: str, underlying_symbol: str, expiry_date: str
    ) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_contracts(
            exchange=exchange,
            underlying_symbol=underlying_symbol,
            expiry_date=expiry_date,
        )

    def get_historical_candles(
        self,
        exchange: str,
        segment: str,
        groww_symbol: str,
        start_time: str,
        end_time: str,
        candle_interval: str,
    ) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_historical_candles(
            exchange=exchange,
            segment=segment,
            groww_symbol=groww_symbol,
            start_time=start_time,
            end_time=end_time,
            candle_interval=candle_interval,
        )

    def get_quote(self, exchange: str, segment: str, trading_symbol: str) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_quote(
            exchange=exchange, segment=segment, trading_symbol=trading_symbol
        )

    def get_option_chain(
        self, exchange: str, underlying: str, expiry_date: str
    ) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_option_chain(
            exchange=exchange, underlying=underlying, expiry_date=expiry_date
        )

    def get_greeks(self, exchange: str, underlying: str, trading_symbol: str, expiry: str) -> dict[str, Any]:
        self._rate_limiter.acquire()
        if hasattr(self.sdk, "get_greeks"):
            return self.sdk.get_greeks(
                exchange=exchange,
                underlying=underlying,
                trading_symbol=trading_symbol,
                expiry=expiry,
            )
        return {}

    def place_order(self, **kwargs: Any) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.place_order(**kwargs)

    def modify_order(self, **kwargs: Any) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.modify_order(**kwargs)

    def cancel_order(self, **kwargs: Any) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.cancel_order(**kwargs)

    def get_order_list(self, timeout: int = 5) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_order_list(timeout=timeout)

    def get_order_detail(self, groww_order_id: str, segment: str) -> dict[str, Any]:
        self._rate_limiter.acquire()
        if hasattr(self.sdk, "get_order_detail"):
            return self.sdk.get_order_detail(groww_order_id=groww_order_id, segment=segment)
        return self.sdk.get_order_list(timeout=5)

    def get_positions_for_user(self, segment: str | None = None) -> dict[str, Any]:
        self._rate_limiter.acquire()
        if segment:
            return self.sdk.get_positions_for_user(segment=segment)
        return self.sdk.get_positions_for_user()

    def get_available_margin_details(self) -> dict[str, Any]:
        self._rate_limiter.acquire()
        return self.sdk.get_available_margin_details()
