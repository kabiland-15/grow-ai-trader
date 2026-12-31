"""Realistic Indian NSE F&O options transaction cost & slippage calculator."""

from __future__ import annotations

from trader.config import ChargeScheduleConfig
from trader.domain.enums import DataProvenance, OrderSide
from trader.domain.models import CostBreakdown


class IndiaOptionsCostCalculator:
    """Computes estimated brokerage, STT, NSE txn fee, SEBI fee, stamp duty, IPFT, and GST."""

    def __init__(self, schedule: ChargeScheduleConfig) -> None:
        self.schedule = schedule

    def calculate(
        self, price: float, quantity: int, side: OrderSide
    ) -> CostBreakdown:
        turnover = max(0.0, price * quantity)
        brokerage = self.schedule.brokerage_per_order_inr if turnover > 0 else 0.0
        stt = turnover * (self.schedule.stt_sell_pct / 100.0) if side == OrderSide.SELL else 0.0
        exchange_txn = turnover * (self.schedule.exchange_txn_pct / 100.0)
        sebi_fee = turnover * (self.schedule.sebi_turnover_pct / 100.0)
        ipft = turnover * (self.schedule.ipft_pct / 100.0)
        stamp_duty = turnover * (self.schedule.stamp_duty_buy_pct / 100.0) if side == OrderSide.BUY else 0.0
        gst = (brokerage + exchange_txn + sebi_fee) * (self.schedule.gst_pct / 100.0)
        total = brokerage + stt + exchange_txn + sebi_fee + ipft + stamp_duty + gst

        return CostBreakdown(
            brokerage=round(brokerage, 2),
            stt=round(stt, 2),
            exchange_txn=round(exchange_txn, 2),
            sebi_fee=round(sebi_fee, 2),
            stamp_duty=round(stamp_duty, 2),
            ipft=round(ipft, 2),
            gst=round(gst, 2),
            total=round(total, 2),
            provenance=DataProvenance.ESTIMATED_COST,
        )
