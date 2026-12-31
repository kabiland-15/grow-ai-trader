"""Six specialist research agents with zero broker/execution access."""

from __future__ import annotations

import uuid

from trader.domain.enums import MarketBias, MarketRegime
from trader.research.schemas import ResearchContext, ResearchReport, SpecialistAssessment


class BullishResearchAgent:
    name = "BullishResearchAgent"

    def analyze(self, ctx: ResearchContext) -> SpecialistAssessment:
        ind = ctx.indicators
        evidence: list[str] = []
        contra: list[str] = []
        ema9, ema21 = ind.get("ema_9"), ind.get("ema_21")
        vwap, rsi, macd_h = ind.get("vwap"), ind.get("rsi_14"), ind.get("macd_hist")

        score = 0.0
        if ema9 and ema21 and ema9 > ema21:
            evidence.append(f"EMA9 ({ema9:.1f}) above EMA21 ({ema21:.1f}) indicates upward momentum.")
            score += 0.3
        elif ema9 and ema21:
            contra.append(f"EMA9 ({ema9:.1f}) remains below EMA21 ({ema21:.1f}).")
        if vwap and ctx.spot_price > vwap:
            evidence.append(f"Spot ({ctx.spot_price:.1f}) trading above intraday VWAP ({vwap:.1f}).")
            score += 0.25
        if rsi is not None and 50 <= rsi <= 72:
            evidence.append(f"RSI(14) at {rsi:.1f} supports bullish continuation without extreme exhaustion.")
            score += 0.2
        if macd_h is not None and macd_h > 0:
            evidence.append(f"MACD histogram positive ({macd_h:.2f}).")
            score += 0.15
        pcr = ctx.option_summary.get("pcr")
        if pcr is not None and pcr >= 1.1:
            evidence.append(f"Put/Call OI ratio ({pcr:.2f}) indicates put writing support.")
            score += 0.1

        bias = MarketBias.BULLISH if score >= 0.5 else MarketBias.NEUTRAL
        return SpecialistAssessment(
            agent_name=self.name,
            bias=bias,
            confidence=round(min(0.9, 0.3 + score * 0.6), 3),
            summary="Constructive upside case based on trend and VWAP positioning." if bias == MarketBias.BULLISH else "Insufficient bullish alignment.",
            supporting_evidence=evidence,
            contradicting_evidence=contra,
            risks=["Intraday reversal below VWAP invalidates bullish thesis."],
            missing_information=ctx.missing_fields[:2],
        )


class BearishResearchAgent:
    name = "BearishResearchAgent"

    def analyze(self, ctx: ResearchContext) -> SpecialistAssessment:
        ind = ctx.indicators
        evidence: list[str] = []
        contra: list[str] = []
        ema9, ema21 = ind.get("ema_9"), ind.get("ema_21")
        vwap, rsi, macd_h = ind.get("vwap"), ind.get("rsi_14"), ind.get("macd_hist")

        score = 0.0
        if ema9 and ema21 and ema9 < ema21:
            evidence.append(f"EMA9 ({ema9:.1f}) below EMA21 ({ema21:.1f}) indicates downward pressure.")
            score += 0.3
        elif ema9 and ema21:
            contra.append(f"EMA9 ({ema9:.1f}) remains above EMA21 ({ema21:.1f}).")
        if vwap and ctx.spot_price < vwap:
            evidence.append(f"Spot ({ctx.spot_price:.1f}) trading below intraday VWAP ({vwap:.1f}).")
            score += 0.25
        if rsi is not None and 28 <= rsi <= 50:
            evidence.append(f"RSI(14) at {rsi:.1f} favors bearish momentum.")
            score += 0.2
        if macd_h is not None and macd_h < 0:
            evidence.append(f"MACD histogram negative ({macd_h:.2f}).")
            score += 0.15
        pcr = ctx.option_summary.get("pcr")
        if pcr is not None and pcr <= 0.85:
            evidence.append(f"Put/Call OI ratio ({pcr:.2f}) signals heavier call writing resistance.")
            score += 0.1

        bias = MarketBias.BEARISH if score >= 0.5 else MarketBias.NEUTRAL
        return SpecialistAssessment(
            agent_name=self.name,
            bias=bias,
            confidence=round(min(0.9, 0.3 + score * 0.6), 3),
            summary="Downside thesis supported by trend/VWAP breakdown." if bias == MarketBias.BEARISH else "Insufficient bearish alignment.",
            supporting_evidence=evidence,
            contradicting_evidence=contra,
            risks=["Short-covering squeeze above VWAP/EMA21."],
            missing_information=ctx.missing_fields[:2],
        )


class QuantitativeResearchAgent:
    name = "QuantitativeResearchAgent"

    def analyze(self, ctx: ResearchContext) -> SpecialistAssessment:
        ind = ctx.indicators
        vol_ratio = ind.get("volume_ratio")
        rvol = ind.get("realized_volatility")
        z = ind.get("vwap_zscore")
        evidence: list[str] = [f"Classified market regime: {ctx.market_regime.value}."]
        risks: list[str] = []

        if rvol is not None:
            evidence.append(f"Realized intraday volatility (annualized est.): {rvol:.2%}.")
            if rvol > 0.30:
                risks.append("Elevated realized volatility increases stop-out probability.")
        if vol_ratio is not None:
            evidence.append(f"Relative volume ratio vs SMA(20): {vol_ratio:.2f}x.")
        if z is not None and abs(z) >= 1.8:
            risks.append(f"Price stretched from VWAP (z-score {z:.2f}); mean-reversion risk elevated.")

        if ctx.market_regime == MarketRegime.TRENDING_UP:
            bias, conf = MarketBias.BULLISH, 0.68
        elif ctx.market_regime == MarketRegime.TRENDING_DOWN:
            bias, conf = MarketBias.BEARISH, 0.68
        else:
            bias, conf = MarketBias.NEUTRAL, 0.50

        return SpecialistAssessment(
            agent_name=self.name,
            bias=bias,
            confidence=conf,
            summary=f"Quantitative regime check indicates {ctx.market_regime.value}.",
            supporting_evidence=evidence,
            risks=risks,
            missing_information=[],
        )


class DerivativesResearchAgent:
    name = "DerivativesResearchAgent"

    def analyze(self, ctx: ResearchContext) -> SpecialistAssessment:
        opt = ctx.option_summary
        pcr = opt.get("pcr")
        contracts = opt.get("contracts", 0)
        evidence: list[str] = []
        missing: list[str] = []
        risks: list[str] = []

        if contracts == 0:
            missing.append("No option contracts present at timestamp.")
        else:
            evidence.append(f"Observed {contracts} active option contracts.")
        if pcr is not None:
            evidence.append(f"Observed Put/Call OI ratio: {pcr:.2f}.")
        if not opt.get("greeks_observed"):
            missing.append("Broker-observed Greeks unavailable; cannot rely on observed IV/Delta.")
            risks.append("Unverified historical IV creates option pricing/theta uncertainty.")
        if not opt.get("bid_ask_observed"):
            missing.append("Order-book bid/ask depth unavailable.")

        if pcr is not None and pcr > 1.15:
            bias, conf = MarketBias.BULLISH, 0.60
        elif pcr is not None and pcr < 0.8:
            bias, conf = MarketBias.BEARISH, 0.60
        else:
            bias, conf = MarketBias.NEUTRAL, 0.45

        return SpecialistAssessment(
            agent_name=self.name,
            bias=bias,
            confidence=conf,
            summary="Derivatives positioning and liquidity quality review.",
            supporting_evidence=evidence,
            risks=risks,
            missing_information=missing,
        )


class RiskResearchAgent:
    name = "RiskResearchAgent"

    def analyze(self, ctx: ResearchContext) -> SpecialistAssessment:
        risks: list[str] = []
        rvol = ctx.indicators.get("realized_volatility")
        if rvol is not None and rvol > 0.32:
            risks.append("High realized volatility regime warrants tighter exposure or standing aside.")
        if ctx.market_regime == MarketRegime.EXPIRY_CHOP:
            risks.append("Expiry-day choppy regime carries severe theta decay for long options.")
        if ctx.missing_fields:
            risks.append(f"{len(ctx.missing_fields)} external/market data fields missing at decision time.")
        if ctx.economic_events:
            risks.append(f"Scheduled macro events: {', '.join(ctx.economic_events[:2])}.")

        return SpecialistAssessment(
            agent_name=self.name,
            bias=MarketBias.NEUTRAL,
            confidence=0.70 if risks else 0.55,
            summary="Flags execution, volatility, theta, and data-quality risks. Cannot override RiskEngine.",
            supporting_evidence=["All trades remain subject to deterministic RiskEngine limits."],
            risks=risks or ["Standard intraday NIFTY options gap/theta risk applies."],
            missing_information=ctx.missing_fields,
        )


class ResearchSupervisor:
    name = "ResearchSupervisor"

    def synthesize(
        self,
        ctx: ResearchContext,
        assessments: list[SpecialistAssessment],
        provider: str = "structured_deterministic",
    ) -> ResearchReport:
        bull_votes = sum(a.confidence for a in assessments if a.bias == MarketBias.BULLISH)
        bear_votes = sum(a.confidence for a in assessments if a.bias == MarketBias.BEARISH)

        if bull_votes > 0.9 and bear_votes > 0.9 and abs(bull_votes - bear_votes) < 0.35:
            final_bias = MarketBias.CONFLICTING
            final_conf = 0.40
        elif bull_votes - bear_votes >= 0.45:
            final_bias = MarketBias.BULLISH
            final_conf = min(0.85, round(bull_votes / max(bull_votes + bear_votes + 0.5, 1.0), 3))
        elif bear_votes - bull_votes >= 0.45:
            final_bias = MarketBias.BEARISH
            final_conf = min(0.85, round(bear_votes / max(bull_votes + bear_votes + 0.5, 1.0), 3))
        else:
            final_bias = MarketBias.NEUTRAL
            final_conf = 0.45

        supporting: list[str] = []
        contradicting: list[str] = []
        risks: list[str] = []
        missing: list[str] = list(ctx.missing_fields)

        for a in assessments:
            supporting.extend(a.supporting_evidence)
            contradicting.extend(a.contradicting_evidence)
            risks.extend(a.risks)
            missing.extend(a.missing_information)

        dedup = lambda items: list(dict.fromkeys(items))

        return ResearchReport(
            report_id=f"res-{uuid.uuid4().hex[:12]}",
            timestamp=ctx.timestamp,
            underlying=ctx.underlying,
            provider=provider,
            market_bias=final_bias,
            confidence=final_conf,
            market_regime=ctx.market_regime,
            summary=(
                f"Supervisor consensus: {final_bias.value} (informational score {final_conf:.2f}) "
                f"in {ctx.market_regime.value} regime for {ctx.underlying} @ {ctx.spot_price:.1f}."
            ),
            supporting_evidence=dedup(supporting)[:10],
            contradicting_evidence=dedup(contradicting)[:6],
            risks=dedup(risks)[:8],
            missing_information=dedup(missing)[:8],
            data_references=ctx.data_references,
            agent_outputs=assessments,
        )
