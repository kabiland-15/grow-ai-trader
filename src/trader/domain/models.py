"""Strict Pydantic domain models shared across replay, paper, and live trading."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

from trader.domain.enums import (
    DataProvenance,
    Exchange,
    InstrumentType,
    MarketRegime,
    OptionType,
    OrderSide,
    OrderStatus,
    OrderType,
    ProductType,
    RiskDecisionType,
    Segment,
    SignalAction,
    Validity,
)


class Instrument(BaseModel):
    exchange: Exchange
    segment: Segment
    exchange_token: str
    trading_symbol: str
    groww_symbol: str
    name: str = ""
    underlying: str = ""
    instrument_type: InstrumentType
    expiry_date: date | None = None
    strike_price: float | None = None
    lot_size: int = 1
    tick_size: float = 0.05
    freeze_quantity: int | None = None
    is_active: bool = True
    provenance: DataProvenance = DataProvenance.LIVE_BROKER_DATA


class Candle(BaseModel):
    symbol: str
    exchange: Exchange = Exchange.NSE
    segment: Segment = Segment.INDICES
    interval: str
    timestamp: datetime
    close_timestamp: datetime | None = None
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    open_interest: int | None = None
    is_closed: bool = True
    provenance: DataProvenance = DataProvenance.HISTORICAL_FACT


class OptionGreeks(BaseModel):
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    rho: float | None = None
    iv: float | None = None
    is_estimated: bool = False
    source: str = "broker"


class OptionSnapshot(BaseModel):
    timestamp: datetime
    underlying: str
    underlying_price: float | None = None
    expiry_date: date
    strike_price: float
    option_type: OptionType
    groww_symbol: str
    trading_symbol: str
    exchange_token: str
    lot_size: int
    ltp: float
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    bid: float | None = None
    ask: float | None = None
    bid_qty: int | None = None
    ask_qty: int | None = None
    volume: int = 0
    open_interest: int | None = None
    oi_change: int | None = None
    greeks: OptionGreeks | None = None
    provenance: DataProvenance = DataProvenance.HISTORICAL_FACT

    @property
    def spread_pct(self) -> float | None:
        if self.bid is None or self.ask is None or self.bid <= 0 or self.ask < self.bid:
            return None
        mid = (self.bid + self.ask) / 2.0
        if mid <= 0:
            return None
        return ((self.ask - self.bid) / mid) * 100.0


class IndicatorSnapshot(BaseModel):
    timestamp: datetime
    symbol: str
    interval: str
    close: float
    ema_9: float | None = None
    ema_21: float | None = None
    vwap: float | None = None
    vwap_std: float | None = None
    vwap_zscore: float | None = None
    rsi_14: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    macd_hist: float | None = None
    atr_14: float | None = None
    volume: int = 0
    volume_sma_20: float | None = None
    volume_ratio: float | None = None
    realized_volatility: float | None = None
    open_interest: int | None = None
    oi_change: int | None = None
    oi_change_pct: float | None = None
    rolling_high: float | None = None
    rolling_low: float | None = None
    regime: MarketRegime = MarketRegime.UNKNOWN
    candle_count: int = 0


class StrategySignal(BaseModel):
    signal_id: str
    strategy_name: str
    strategy_version: str
    timestamp: datetime
    underlying: str
    action: SignalAction
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    entry_reference_price: float
    stop_loss_points: float
    target_points: float
    regime: MarketRegime = MarketRegime.UNKNOWN
    reason: str
    indicators: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SelectedOption(BaseModel):
    snapshot: OptionSnapshot
    instrument: Instrument
    moneyness_label: str
    score: float
    selection_reason: str
    checks_passed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CostBreakdown(BaseModel):
    brokerage: float = 0.0
    stt: float = 0.0
    exchange_txn: float = 0.0
    sebi_fee: float = 0.0
    stamp_duty: float = 0.0
    ipft: float = 0.0
    gst: float = 0.0
    total: float = 0.0
    provenance: DataProvenance = DataProvenance.ESTIMATED_COST


class OrderRequest(BaseModel):
    order_reference_id: str = Field(min_length=8, max_length=20)
    strategy_name: str
    signal_id: str
    timestamp: datetime
    exchange: Exchange = Exchange.NSE
    segment: Segment = Segment.FNO
    trading_symbol: str
    groww_symbol: str
    exchange_token: str = ""
    side: OrderSide
    order_type: OrderType = OrderType.LIMIT
    product: ProductType = ProductType.MIS
    validity: Validity = Validity.DAY
    quantity: int = Field(gt=0)
    lot_size: int = Field(gt=0)
    price: float | None = None
    trigger_price: float | None = None
    stop_loss_price: float | None = None
    target_price: float | None = None
    is_exit: bool = False
    estimated_slippage_bps: float = 5.0
    spread_pct: float | None = None
    last_data_timestamp: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RiskDecision(BaseModel):
    decision_id: str
    order_reference_id: str
    timestamp: datetime
    decision: RiskDecisionType
    reasons: list[str] = Field(default_factory=list)
    approved_quantity: int = 0
    checks: dict[str, bool] = Field(default_factory=dict)
    snapshot: dict[str, Any] = Field(default_factory=dict)


class OrderRecord(BaseModel):
    order_reference_id: str
    broker_order_id: str | None = None
    strategy_name: str
    signal_id: str
    trading_symbol: str
    groww_symbol: str
    exchange: Exchange = Exchange.NSE
    segment: Segment = Segment.FNO
    side: OrderSide
    order_type: OrderType
    product: ProductType = ProductType.MIS
    validity: Validity = Validity.DAY
    quantity: int
    filled_quantity: int = 0
    lot_size: int = 1
    requested_price: float | None = None
    average_fill_price: float | None = None
    stop_loss_price: float | None = None
    target_price: float | None = None
    status: OrderStatus = OrderStatus.CREATED
    is_exit: bool = False
    is_simulated: bool = True
    rejection_reason: str | None = None
    costs: CostBreakdown = Field(default_factory=CostBreakdown)
    created_at: datetime
    updated_at: datetime
    ambiguous_intrabar: bool = False
    fill_assumption: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class FillReport(BaseModel):
    fill_id: str
    order_reference_id: str
    broker_order_id: str | None = None
    timestamp: datetime
    quantity: int
    fill_price: float
    costs: CostBreakdown = Field(default_factory=CostBreakdown)
    slippage_applied: float = 0.0
    is_simulated: bool = True
    ambiguous_intrabar: bool = False
    fill_assumption: str | None = None


class Position(BaseModel):
    position_id: str
    strategy_name: str
    trading_symbol: str
    groww_symbol: str
    exchange_token: str = ""
    segment: Segment = Segment.FNO
    option_type: OptionType | None = None
    strike_price: float | None = None
    expiry_date: date | None = None
    lot_size: int = 1
    quantity: int
    average_entry_price: float
    current_price: float
    stop_loss_price: float | None = None
    target_price: float | None = None
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    entry_costs: float = 0.0
    opened_at: datetime
    updated_at: datetime
    is_open: bool = True
    entry_order_ref: str = ""
    signal_id: str = ""
    entry_reason: str = ""
    ai_bias_at_entry: str | None = None


class TradeRecord(BaseModel):
    trade_id: str
    strategy_name: str
    signal_id: str
    trading_symbol: str
    groww_symbol: str
    option_type: str | None = None
    strike_price: float | None = None
    expiry_date: date | None = None
    quantity: int
    lot_size: int = 1
    side: OrderSide = OrderSide.BUY
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    gross_pnl: float
    total_costs: float
    net_pnl: float
    exit_reason: str
    entry_reason: str = ""
    market_regime: str = "UNKNOWN"
    ai_bias: str | None = None
    ai_confidence: float | None = None
    is_simulated: bool = True
    ambiguous_intrabar: bool = False
    fill_assumption: str | None = None
    holding_seconds: float = 0.0


class MarginInfo(BaseModel):
    available_cash: float
    used_margin: float = 0.0
    collateral: float = 0.0
    net_available: float
    currency: str = "INR"
    timestamp: datetime
    is_simulated: bool = True


class DataCompletenessReport(BaseModel):
    underlying: str
    trading_date: str
    interval: str
    underlying_candle_count: int
    expected_candle_count: int
    missing_intervals: list[str] = Field(default_factory=list)
    option_contracts_available: int = 0
    option_candles_available: int = 0
    has_volume: bool = False
    has_open_interest: bool = False
    has_historical_greeks: bool = False
    has_historical_bid_ask: bool = False
    has_historical_option_chain_snapshots: bool = False
    completeness_pct: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    can_test_underlying_signals: bool = False
    can_test_option_execution: bool = False
