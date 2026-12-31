"""Environment readiness checker."""

from __future__ import annotations

from trader.config import get_platform_config, get_settings


def main() -> None:
    s = get_settings()
    cfg = get_platform_config()
    print("=== Grow AI Trader Environment Check ===")
    print(f"Trading Mode       : {s.trading_mode.value}")
    print(f"ENABLE_LIVE_AUTO   : {s.enable_live_auto} (must remain false until explicit activation)")
    print(f"Groww Creds Set    : {s.has_groww_credentials()}")
    print(f"Groww Auth Mode    : {s.groww_auth_mode}")
    print(f"Tauric Enabled     : {s.tauric_enabled}")
    print(f"Database URL       : {s.database_url.split('@')[-1] if '@' in s.database_url else s.database_url}")
    print(f"Redis Enabled      : {s.redis_enabled}")
    print(f"Risk Max Daily Loss: INR {cfg.risk.max_daily_loss_inr}")
    print(f"Risk Max Per Trade : INR {cfg.risk.max_risk_per_trade_inr}")
    print(f"Strategies Loaded  : {list(cfg.strategies.keys())}")


if __name__ == "__main__":
    main()
