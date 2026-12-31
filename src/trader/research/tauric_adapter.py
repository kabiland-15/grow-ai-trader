"""TauricResearchAdapter wrapping official TradingAgentsGraph with strict offline fallback."""

from __future__ import annotations

from typing import Any

from trader.config import ResearchConfig, Settings
from trader.domain.enums import MarketBias
from trader.logging_setup import get_logger
from trader.research.agents import (
    BearishResearchAgent,
    BullishResearchAgent,
    DerivativesResearchAgent,
    QuantitativeResearchAgent,
    ResearchSupervisor,
    RiskResearchAgent,
)
from trader.research.schemas import ResearchContext, ResearchReport

logger = get_logger(__name__)


class TauricResearchAdapter:
    """Adapter exposing a single validated ResearchReport interface.

    By design, this adapter NEVER receives Groww API credentials or order functions.
    """

    def __init__(self, settings: Settings, config: ResearchConfig) -> None:
        self._settings = settings
        self._config = config
        self._bull = BullishResearchAgent()
        self._bear = BearishResearchAgent()
        self._quant = QuantitativeResearchAgent()
        self._deriv = DerivativesResearchAgent()
        self._risk = RiskResearchAgent()
        self._supervisor = ResearchSupervisor()
        self._tauric_graph: Any = None
        self._tauric_available = False

        if settings.tauric_enabled and config.use_tauric_live_graph:
            self._init_tauric_graph()

    def _init_tauric_graph(self) -> None:
        try:
            from tradingagents.default_config import DEFAULT_CONFIG
            from tradingagents.graph.trading_graph import TradingAgentsGraph

            ta_cfg = dict(DEFAULT_CONFIG)
            ta_cfg["llm_provider"] = self._settings.tauric_llm_provider
            ta_cfg["deep_think_llm"] = self._settings.tauric_deep_model
            ta_cfg["quick_think_llm"] = self._settings.tauric_quick_model
            ta_cfg["max_debate_rounds"] = self._config.max_debate_rounds
            self._tauric_graph = TradingAgentsGraph(debug=False, config=ta_cfg)
            self._tauric_available = True
            logger.info("tauric_graph_initialized", provider=self._settings.tauric_llm_provider)
        except Exception as exc:
            logger.warning("tauric_graph_unavailable_using_deterministic", error=str(exc))
            self._tauric_available = False

    def run_research(self, context: ResearchContext, allow_live_llm: bool = False) -> ResearchReport:
        """Execute all 6 specialist roles and synthesize strict JSON ResearchReport."""
        assessments = [
            self._bull.analyze(context),
            self._bear.analyze(context),
            self._quant.analyze(context),
            self._deriv.analyze(context),
            self._risk.analyze(context),
        ]

        provider = "structured_deterministic"
        raw_meta: dict[str, Any] = {}

        if allow_live_llm and self._tauric_available and self._tauric_graph is not None:
            try:
                trade_date = context.timestamp.strftime("%Y-%m-%d")
                ticker = f"^{context.underlying}" if context.underlying == "NIFTY" else context.underlying
                state, decision = self._tauric_graph.propagate(ticker, trade_date)
                provider = "tauric_trading_agents"
                raw_meta["tauric_decision"] = str(decision)[:500]
                raw_meta["tauric_state_keys"] = list(state.keys()) if isinstance(state, dict) else []
            except Exception as exc:
                logger.warning("tauric_propagate_failed_falling_back", error=str(exc))
                raw_meta["fallback_reason"] = str(exc)

        report = self._supervisor.synthesize(context, assessments, provider=provider)
        if raw_meta:
            report = report.model_copy(update={"raw_metadata": raw_meta})
            # Reconcile explicit Tauric textual bias only as informational annotation
            dec = str(raw_meta.get("tauric_decision", "")).upper()
            if "BUY" in dec and report.market_bias == MarketBias.NEUTRAL:
                report = report.model_copy(update={"market_bias": MarketBias.BULLISH})
            elif "SELL" in dec and report.market_bias == MarketBias.NEUTRAL:
                report = report.model_copy(update={"market_bias": MarketBias.BEARISH})
        return report

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self._config.enabled,
            "tauric_live_graph_available": self._tauric_available,
            "active_provider": "tauric_trading_agents" if self._tauric_available else "structured_deterministic",
            "llm_provider": self._settings.tauric_llm_provider,
            "schedule_interval_minutes": self._config.schedule_interval_minutes,
        }
