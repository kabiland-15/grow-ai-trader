"""Strict JSON schemas for AI financial research outputs (informational only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from trader.domain.enums import MarketBias, MarketRegime


class SpecialistAssessment(BaseModel):
    agent_name: str
    bias: MarketBias
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class ResearchContext(BaseModel):
    """Point-in-time market context fed into research agents (zero future data)."""

    timestamp: datetime
    underlying: str = "NIFTY"
    spot_price: float
    interval: str = "5minute"
    market_regime: MarketRegime = MarketRegime.UNKNOWN
    indicators: dict[str, Any] = Field(default_factory=dict)
    option_summary: dict[str, Any] = Field(default_factory=dict)
    global_context: list[str] = Field(default_factory=list)
    economic_events: list[str] = Field(default_factory=list)
    news_headlines: list[str] = Field(default_factory=list)
    data_references: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)


class ResearchReport(BaseModel):
    """Supervisor-synthesized structured research output.

    NOTE: AI confidence is strictly informational and must NEVER be interpreted
    as a guaranteed probability of profit or used to bypass risk controls.
    """

    report_id: str
    timestamp: datetime
    underlying: str
    provider: str  # "tauric_trading_agents" | "structured_deterministic"
    market_bias: MarketBias
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_disclaimer: str = (
        "Informational research confidence only; NOT a probability of profit and cannot bypass RiskEngine."
    )
    market_regime: MarketRegime = MarketRegime.UNKNOWN
    summary: str
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    data_references: list[str] = Field(default_factory=list)
    agent_outputs: list[SpecialistAssessment] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
