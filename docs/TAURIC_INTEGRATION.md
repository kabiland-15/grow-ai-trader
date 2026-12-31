# Tauric Research TradingAgents Integration

Official project inspected: `https://github.com/TauricResearch/TradingAgents`

## Actual Upstream Interface
TradingAgents is built on **LangGraph** and **LangChain**, with Python `>=3.10` (3.11/3.12 recommended).

Programmatic Python entrypoint:
```python
from tradingagents.graph.trading_graph import TradingAgentsGraph
from tradingagents.default_config import DEFAULT_CONFIG

config = DEFAULT_CONFIG.copy()
# Customize LLM provider (OpenAI / Anthropic / Google Gemini / Ollama / DeepSeek)
# and quick-think / deep-think model names, debate rounds, etc.
ta = TradingAgentsGraph(debug=False, config=config)
state, decision = ta.propagate(ticker, date_str)
```

Note: Because TradingAgents depends on external LLM API keys and heavy LangChain/yfinance packages designed primarily for US equities (SEC EDGAR, Reddit, StockTwits), it is **NOT** safe or accurate to invoke `ta.propagate("NIFTY", date)` blindly on every intraday candle or expect native NSE F&O option-chain reasoning without adaptation.

## Our `TauricResearchAdapter` Architecture
1. **Protocol-driven adapter** supporting two backends:
   - `TAURIC_LIVE`: Wraps the real `TradingAgentsGraph` (when `tradingagents` + LLM API key are installed and enabled), injecting point-in-time NSE/NIFTY context and post-processing into strict Pydantic JSON.
   - `STRUCTURED_DETERMINISTIC` (default offline/replay mode): Runs the exact same 6 specialist agent roles deterministically using strictly point-in-time market context (indicators, regime, OI, Greeks where valid, news/event context) so historical replay, backtesting comparisons, and tests are **100% reproducible, zero-look-ahead, and require no API keys**.
2. **Six Specialist Research Agents**:
   - `BullishResearchAgent`
   - `BearishResearchAgent`
   - `QuantitativeResearchAgent`
   - `DerivativesResearchAgent`
   - `RiskResearchAgent`
   - `ResearchSupervisor` (synthesizes structured JSON output)
3. **Strict Output Schema** (`ResearchReport`):
   - `market_bias` (`BULLISH` / `BEARISH` / `NEUTRAL` / `CONFLICTING`)
   - `confidence` (`0.0` to `1.0`, explicitly labeled informational, **not** probability of profit)
   - `supporting_evidence`
   - `contradicting_evidence`
   - `risks`
   - `missing_information`
   - `timestamp` (simulated clock in replay, UTC/IST in live)
   - `data_references`
   - `provider` (`tauric_trading_agents` | `deterministic_fallback`)
4. **Scheduling**:
   - Invoked at configurable intervals (default: every 15 minutes during market hours) or on regime change / high-volatility events.
   - Never invoked on every tick.
5. **Hard Safety Boundary**:
   - No AI agent ever imports or calls Groww execution adapters or holds credentials.
   - Research reports cannot override quantitative entry conditions or `RiskEngine` rejections.
