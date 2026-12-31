"""Configuration management loading .env and YAML configs with Pydantic validation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from trader.domain.enums import TradingMode

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


class AppYamlConfig(BaseModel):
    name: str = "grow-ai-trader"
    default_mode: TradingMode = TradingMode.HISTORICAL_REPLAY
    underlying: str = "NIFTY"
    exchange: str = "NSE"
    timezone: str = "Asia/Kolkata"
    market_open: str = "09:15"
    market_close: str = "15:30"
    square_off_time: str = "15:20"
    candle_interval: str = "5minute"


class ResearchConfig(BaseModel):
    enabled: bool = True
    schedule_interval_minutes: int = 15
    min_regime_change_cooldown_minutes: int = 10
    max_debate_rounds: int = 2
    use_tauric_live_graph: bool = False
    stale_after_minutes: int = 30


class ReplayConfig(BaseModel):
    default_speed: int = 10
    allowed_speeds: list[int] = Field(default_factory=lambda: [1, 5, 10, 20, 50, 100])
    ambiguous_intrabar_policy: str = "STOP_LOSS_FIRST"
    default_slippage_bps: float = 5.0
    default_spread_bps: float = 10.0
    order_latency_ms: int = 250
    partial_fill_probability: float = 0.0
    initial_capital: float = 200_000.0


class OptionsSelectionConfig(BaseModel):
    moneyness_rule: str = "ATM"
    allowed_moneyness: list[str] = Field(default_factory=lambda: ["ATM", "ITM_1", "OTM_1", "OTM_2"])
    min_volume: int = 100
    min_open_interest: int = 1000
    max_bid_ask_spread_pct: float = 2.0
    max_premium: float = 500.0
    min_premium: float = 10.0
    min_abs_delta: float = 0.25
    max_abs_delta: float = 0.75
    require_greeks_in_live: bool = True
    allow_estimated_greeks_in_replay: bool = True
    prefer_nearest_expiry: bool = True
    avoid_expiry_day_after: str = "14:00"


class RiskLimitsConfig(BaseModel):
    max_risk_per_trade_pct: float = 1.5
    max_risk_per_trade_inr: float = 5000.0
    max_daily_loss_inr: float = 10000.0
    max_daily_trades: int = 6
    max_concurrent_positions: int = 2
    max_exposure_inr: float = 100000.0
    max_lots_per_order: int = 4
    max_spread_pct: float = 2.0
    max_slippage_bps: float = 25.0
    stale_data_seconds: int = 120
    require_stop_loss: bool = True
    max_order_ops_per_second: int = 5
    duplicate_window_seconds: int = 30
    session_start: str = "09:20"
    session_end: str = "15:10"
    kill_switch_policy: str = "SQUARE_OFF_ALL"
    reconciliation_interval_seconds: int = 30
    block_entries_on_reconciliation_failure: bool = True
    min_ai_alignment_score: float = 0.0


class ChargeScheduleConfig(BaseModel):
    brokerage_per_order_inr: float = 20.0
    stt_sell_pct: float = 0.10
    exchange_txn_pct: float = 0.03503
    sebi_turnover_pct: float = 0.0001
    stamp_duty_buy_pct: float = 0.003
    gst_pct: float = 18.0
    ipft_pct: float = 0.0005


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Operating Mode (safe defaults enforced)
    trading_mode: TradingMode = TradingMode.HISTORICAL_REPLAY
    enable_live_auto: bool = False
    app_env: str = "development"
    log_level: str = "INFO"
    timezone: str = "Asia/Kolkata"

    # Groww Credentials (server-only, never exposed to frontend or AI agents)
    groww_auth_mode: str = "access_token"
    groww_api_key: str = ""
    groww_api_secret: str = ""
    groww_access_token: str = ""
    groww_totp_secret: str = ""
    groww_instrument_master_url: str = (
        "https://growwapi-assets.groww.in/instruments/instrument.csv"
    )
    groww_rate_limit_ops: int = 5

    # Tauric / LLM
    tauric_enabled: bool = False
    tauric_llm_provider: str = "openai"
    tauric_deep_model: str = "gpt-4o"
    tauric_quick_model: str = "gpt-4o-mini"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    google_api_key: str = ""

    # Persistence
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'grow_ai_trader.db'}"
    redis_url: str = "redis://localhost:6379/0"
    redis_enabled: bool = False

    # API Auth
    jwt_secret_key: str = "dev-only-insecure-secret-change-in-production-0000000000"
    admin_username: str = "operator"
    admin_password: str = "operator123"
    access_token_expire_minutes: int = 480

    # Directories
    data_cache_dir: str = str(PROJECT_ROOT / "data" / "cache")
    data_datasets_dir: str = str(PROJECT_ROOT / "data" / "datasets")
    log_dir: str = str(PROJECT_ROOT / "logs")

    # Alerts & CORS
    alert_webhook_url: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def has_groww_credentials(self) -> bool:
        return bool(
            self.groww_access_token
            or (self.groww_api_key and self.groww_api_secret)
            or (self.groww_api_key and self.groww_totp_secret)
        )


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


class PlatformConfig(BaseModel):
    app: AppYamlConfig = Field(default_factory=AppYamlConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    replay: ReplayConfig = Field(default_factory=ReplayConfig)
    options: OptionsSelectionConfig = Field(default_factory=OptionsSelectionConfig)
    risk: RiskLimitsConfig = Field(default_factory=RiskLimitsConfig)
    charges: ChargeScheduleConfig = Field(default_factory=ChargeScheduleConfig)
    strategies: dict[str, dict[str, Any]] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_platform_config() -> PlatformConfig:
    base = _load_yaml(CONFIG_DIR / "settings.yaml")
    risk_yaml = _load_yaml(CONFIG_DIR / "risk_limits.yaml")
    strategies_yaml = _load_yaml(CONFIG_DIR / "strategies.yaml")
    charges_yaml = _load_yaml(CONFIG_DIR / "charges_india.yaml")

    return PlatformConfig(
        app=AppYamlConfig.model_validate(base.get("app", {})),
        research=ResearchConfig.model_validate(base.get("research", {})),
        replay=ReplayConfig.model_validate(base.get("replay", {})),
        options=OptionsSelectionConfig.model_validate(base.get("options", {})),
        risk=RiskLimitsConfig.model_validate(risk_yaml.get("risk", {})),
        charges=ChargeScheduleConfig.model_validate(charges_yaml.get("options", {})),
        strategies=strategies_yaml.get("strategies", {}),
    )
