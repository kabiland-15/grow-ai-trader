"""Core trading domain enumerations."""

from __future__ import annotations

from enum import Enum


class TradingMode(str, Enum):
    HISTORICAL_REPLAY = "HISTORICAL_REPLAY"
    LIVE_PAPER = "LIVE_PAPER"
    LIVE_AUTO = "LIVE_AUTO"


class Exchange(str, Enum):
    NSE = "NSE"
    BSE = "BSE"


class Segment(str, Enum):
    CASH = "CASH"
    FNO = "FNO"
    INDICES = "INDICES"


class InstrumentType(str, Enum):
    EQ = "EQ"
    INDEX = "INDEX"
    FUT = "FUT"
    CE = "CE"
    PE = "PE"


class OptionType(str, Enum):
    CE = "CE"
    PE = "PE"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_LOSS = "SL"
    STOP_LOSS_MARKET = "SL_M"


class ProductType(str, Enum):
    MIS = "MIS"
    NRML = "NRML"
    CNC = "CNC"


class Validity(str, Enum):
    DAY = "DAY"
    IOC = "IOC"


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    RISK_APPROVED = "RISK_APPROVED"
    RISK_REJECTED = "RISK_REJECTED"
    SUBMITTING = "SUBMITTING"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    OPEN = "OPEN"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    UNKNOWN_RECONCILIATION = "UNKNOWN_RECONCILIATION"


class SignalAction(str, Enum):
    BUY_CE = "BUY_CE"
    BUY_PE = "BUY_PE"
    EXIT = "EXIT"
    HOLD = "HOLD"


class MarketBias(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    CONFLICTING = "CONFLICTING"


class MarketRegime(str, Enum):
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    RANGING = "RANGING"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    EXPIRY_CHOP = "EXPIRY_CHOP"
    UNKNOWN = "UNKNOWN"


class RiskDecisionType(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ReplayState(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class KillSwitchPolicy(str, Enum):
    CANCEL_ONLY = "CANCEL_ONLY"
    SQUARE_OFF_ALL = "SQUARE_OFF_ALL"


class DataProvenance(str, Enum):
    HISTORICAL_FACT = "HISTORICAL_FACT"
    LIVE_BROKER_DATA = "LIVE_BROKER_DATA"
    SIMULATED_FILL = "SIMULATED_FILL"
    ESTIMATED_GREEKS = "ESTIMATED_GREEKS"
    ESTIMATED_COST = "ESTIMATED_COST"
    SYNTHETIC_SAMPLE = "SYNTHETIC_SAMPLE"
