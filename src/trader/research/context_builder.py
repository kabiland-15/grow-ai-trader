"""Point-in-time ResearchContextBuilder strictly limited to data available at clock.now()."""

from __future__ import annotations

from datetime import datetime

from trader.domain.models import IndicatorSnapshot, OptionSnapshot
from trader.research.schemas import ResearchContext


class ResearchContextBuilder:
    def build(
        self,
        timestamp: datetime,
        underlying: str,
        indicators: IndicatorSnapshot,
        option_snapshots: list[OptionSnapshot],
        global_context: list[str] | None = None,
        economic_events: list[str] | None = None,
        news_headlines: list[str] | None = None,
    ) -> ResearchContext:
        missing: list[str] = []
        refs = [f"candle:{indicators.symbol}:{indicators.interval}@{indicators.timestamp.isoformat()}"]

        # Keep only snapshots <= timestamp (strict no-look-ahead)
        valid_snaps = [s for s in option_snapshots if s.timestamp <= timestamp]
        call_oi = sum(s.open_interest or 0 for s in valid_snaps if s.option_type.value == "CE")
        put_oi = sum(s.open_interest or 0 for s in valid_snaps if s.option_type.value == "PE")
        pcr = round(put_oi / call_oi, 3) if call_oi > 0 else None

        has_live_greeks = any(s.greeks and not s.greeks.is_estimated for s in valid_snaps)
        has_bid_ask = any(s.bid is not None and s.ask is not None for s in valid_snaps)
        avg_iv_vals = [s.greeks.iv for s in valid_snaps if s.greeks and s.greeks.iv is not None]
        avg_iv = round(sum(avg_iv_vals) / len(avg_iv_vals), 4) if avg_iv_vals else None

        if not valid_snaps:
            missing.append("No option chain snapshots available at decision timestamp")
        if not has_live_greeks:
            missing.append("Broker-observed option Greeks unavailable (estimates only if enabled)")
        if not has_bid_ask:
            missing.append("Historical bid/ask market depth unavailable")
        if not global_context:
            missing.append("External global market context feed not connected")
        if not economic_events:
            missing.append("Economic calendar feed not connected")
        if not news_headlines:
            missing.append("Live news feed not connected")

        if valid_snaps:
            refs.append(f"option_chain:{underlying}:contracts={len(valid_snaps)}@{timestamp.isoformat()}")

        return ResearchContext(
            timestamp=timestamp,
            underlying=underlying,
            spot_price=indicators.close,
            interval=indicators.interval,
            market_regime=indicators.regime,
            indicators={
                "ema_9": indicators.ema_9,
                "ema_21": indicators.ema_21,
                "vwap": indicators.vwap,
                "vwap_zscore": indicators.vwap_zscore,
                "rsi_14": indicators.rsi_14,
                "macd_hist": indicators.macd_hist,
                "atr_14": indicators.atr_14,
                "volume_ratio": indicators.volume_ratio,
                "realized_volatility": indicators.realized_volatility,
                "oi_change_pct": indicators.oi_change_pct,
            },
            option_summary={
                "contracts": len(valid_snaps),
                "total_call_oi": call_oi,
                "total_put_oi": put_oi,
                "pcr": pcr,
                "avg_iv": avg_iv,
                "greeks_observed": has_live_greeks,
                "bid_ask_observed": has_bid_ask,
            },
            global_context=list(global_context or []),
            economic_events=list(economic_events or []),
            news_headlines=list(news_headlines or []),
            data_references=refs,
            missing_fields=missing,
        )
