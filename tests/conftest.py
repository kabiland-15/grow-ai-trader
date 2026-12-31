from __future__ import annotations

import pytest

from trader.config import PlatformConfig, Settings, get_platform_config
from trader.domain.enums import TradingMode


@pytest.fixture
def test_settings(tmp_path) -> Settings:
    return Settings(
        trading_mode=TradingMode.HISTORICAL_REPLAY,
        enable_live_auto=False,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        redis_enabled=False,
        data_cache_dir=str(tmp_path / "cache"),
        data_datasets_dir=str(tmp_path / "datasets"),
        log_dir=str(tmp_path / "logs"),
        groww_api_key="test_key_secret_value",
        groww_api_secret="super_secret_should_never_leak",
        admin_username="operator",
        admin_password="testpassword",
        jwt_secret_key="test-jwt-secret-key-0123456789abcdef",
    )


@pytest.fixture
def test_config() -> PlatformConfig:
    return get_platform_config().model_copy(deep=True)
