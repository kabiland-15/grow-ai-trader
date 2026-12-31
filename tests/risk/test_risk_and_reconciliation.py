from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from trader.domain.enums import OrderSide, OrderType, RiskDecisionType
from trader.domain.models import MarginInfo, OrderRequest, Position
from trader.execution.position_manager import PositionManager
from trader.risk.engine import RiskEngine
from trader.risk.kill_switch import KillSwitch
from trader.risk.reconciler import BrokerReconciler

IST = ZoneInfo("Asia/Kolkata")


def _sample_request(ts: datetime, ref: str = "GT-ORDER-0001", price: float = 100.0, sl: float = 80.0, qty: int = 75) -> OrderRequest:
    return OrderRequest(
        order_reference_id=ref,
        strategy_name="trend_following",
        signal_id="sig-1",
        timestamp=ts,
        trading_symbol="NIFTY25N2024500CE",
        groww_symbol="NSE-NIFTY-20Nov25-24500-CE",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=qty,
        lot_size=75,
        price=price,
        stop_loss_price=sl,
        target_price=140.0,
        last_data_timestamp=ts,
    )


def test_risk_engine_approves_valid_and_blocks_duplicates(test_config):
    ks = KillSwitch()
    risk = RiskEngine(test_config.risk, ks)
    ts = datetime(2025, 11, 20, 10, 30, tzinfo=IST)
    margin = MarginInfo(available_cash=200_000, net_available=200_000, timestamp=ts)

    d1 = risk.evaluate(_sample_request(ts, "GT-ORDER-0001"), [], margin)
    assert d1.decision == RiskDecisionType.APPROVED

    # Duplicate inside cooldown window must be rejected
    d2 = risk.evaluate(_sample_request(ts, "GT-ORDER-0002"), [], margin)
    assert d2.decision == RiskDecisionType.REJECTED
    assert d2.checks["duplicate_prevention"] is False


def test_kill_switch_blocks_new_entries_allows_exits(test_config):
    ks = KillSwitch()
    risk = RiskEngine(test_config.risk, ks)
    ks.activate("operator", "test emergency")
    ts = datetime(2025, 11, 20, 10, 30, tzinfo=IST)
    margin = MarginInfo(available_cash=200_000, net_available=200_000, timestamp=ts)

    entry = risk.evaluate(_sample_request(ts, "GT-ORDER-0003"), [], margin)
    assert entry.decision == RiskDecisionType.REJECTED
    assert entry.checks["kill_switch_inactive"] is False

    exit_req = _sample_request(ts, "EX-ORDER-0003")
    exit_req = exit_req.model_copy(update={"is_exit": True, "side": OrderSide.SELL})
    exit_dec = risk.evaluate(exit_req, [], margin)
    assert exit_dec.decision == RiskDecisionType.APPROVED


def test_risk_rejects_daily_loss_missing_sl_and_bad_lot(test_config):
    ks = KillSwitch()
    risk = RiskEngine(test_config.risk, ks)
    ts = datetime(2025, 11, 20, 10, 30, tzinfo=IST)
    margin = MarginInfo(available_cash=200_000, net_available=200_000, timestamp=ts)

    bad_sl = _sample_request(ts, "GT-BADSL-001", sl=0.0)
    assert risk.evaluate(bad_sl, [], margin).checks["stop_loss_valid"] is False

    bad_lot = _sample_request(ts, "GT-BADLOT-01", qty=50)
    assert risk.evaluate(bad_lot, [], margin).checks["lot_multiple_valid"] is False

    loss_req = _sample_request(ts, "GT-LOSS-0001")
    loss_dec = risk.evaluate(loss_req, [], margin, daily_pnl=-15_000.0)
    assert loss_dec.decision == RiskDecisionType.REJECTED
    assert loss_dec.checks["daily_loss_limit"] is False


def test_reconciler_blocks_entries_on_mismatch(test_config):
    ks = KillSwitch()
    risk = RiskEngine(test_config.risk, ks)
    reconciler = BrokerReconciler(risk)

    class FakeAdapter:
        def get_positions(self):
            return []

    local_pos = [
        Position(
            position_id="p1",
            strategy_name="trend_following",
            trading_symbol="NIFTY25N2024500CE",
            groww_symbol="NSE-NIFTY-20Nov25-24500-CE",
            quantity=75,
            average_entry_price=100.0,
            current_price=105.0,
            opened_at=datetime(2025, 11, 20, 10, 0, tzinfo=IST),
            updated_at=datetime(2025, 11, 20, 10, 5, tzinfo=IST),
        )
    ]
    res = reconciler.reconcile(local_pos, FakeAdapter())
    assert res.ok is False
    assert risk.reconciliation_ok is False


def test_ambiguous_intrabar_uses_conservative_stop_loss_first():
    pm = PositionManager(ambiguous_intrabar_policy="STOP_LOSS_FIRST")
    now = datetime(2025, 11, 20, 11, 0, tzinfo=IST)
    pm.register_open(
        Position(
            position_id="p1",
            strategy_name="breakout",
            trading_symbol="NIFTY25N2024500CE",
            groww_symbol="NSE-NIFTY-20Nov25-24500-CE",
            quantity=75,
            average_entry_price=100.0,
            current_price=100.0,
            stop_loss_price=85.0,
            target_price=130.0,
            opened_at=now,
            updated_at=now,
        )
    )
    # Candle hits BOTH SL (80 <= 85) and Target (140 >= 130)
    trigger = pm.check_sl_target_on_candle("NSE-NIFTY-20Nov25-24500-CE", 140.0, 80.0, 110.0, now)
    assert trigger is not None
    reason, price, ambiguous, _ = trigger
    assert reason == "STOP_LOSS_AMBIGUOUS"
    assert price == 85.0
    assert ambiguous is True
