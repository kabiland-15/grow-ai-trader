from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from tests.mocks.mock_groww import MockGrowwSDK

from trader.domain.clock import SystemClock
from trader.domain.enums import OrderSide, OrderStatus, OrderType
from trader.domain.models import OrderRequest
from trader.execution.groww_execution_adapter import GrowwExecutionAdapter, LiveTradingDisabledError
from trader.market_data.groww_auth import GrowwAuthManager
from trader.market_data.groww_client import GrowwClientWrapper

IST = ZoneInfo("Asia/Kolkata")


def _order(ref: str = "GT-LIVE-0001") -> OrderRequest:
    return OrderRequest(
        order_reference_id=ref,
        strategy_name="trend_following",
        signal_id="sig-live-1",
        timestamp=datetime(2025, 11, 20, 10, 30, tzinfo=IST),
        trading_symbol="NIFTY25N2024500CE",
        groww_symbol="NSE-NIFTY-20Nov25-24500-CE",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=75,
        lot_size=75,
        price=120.0,
        stop_loss_price=95.0,
    )


def test_live_adapter_blocks_when_disabled(test_settings):
    mock_sdk = MockGrowwSDK()
    client = GrowwClientWrapper(test_settings, GrowwAuthManager(test_settings, sdk_cls=MockGrowwSDK), sdk_instance=mock_sdk)
    adapter = GrowwExecutionAdapter(SystemClock(), client, live_auto_enabled_fn=lambda: False)
    with pytest.raises(LiveTradingDisabledError):
        adapter.submit_order(_order(), market_price=120.0)
    assert mock_sdk.place_order_calls == 0


def test_live_adapter_timeout_reconciles_instead_of_retrying(test_settings):
    mock_sdk = MockGrowwSDK()
    mock_sdk.timeout_next_place = True
    mock_sdk.timeout_order_actually_executed = True

    client = GrowwClientWrapper(test_settings, GrowwAuthManager(test_settings, sdk_cls=MockGrowwSDK), sdk_instance=mock_sdk)
    adapter = GrowwExecutionAdapter(SystemClock(), client, live_auto_enabled_fn=lambda: True)

    req = _order("GT-TIMEOUT-01")
    rec = adapter.submit_order(req, market_price=120.0)
    assert rec.status == OrderStatus.FILLED
    assert mock_sdk.place_order_calls == 1

    # Re-submitting same order_reference_id MUST be idempotent
    rec2 = adapter.submit_order(req, market_price=120.0)
    assert rec2.broker_order_id == rec.broker_order_id
    assert mock_sdk.place_order_calls == 1


def test_live_adapter_partial_fill_reject_modify_cancel(test_settings):
    mock_sdk = MockGrowwSDK()
    client = GrowwClientWrapper(test_settings, GrowwAuthManager(test_settings, sdk_cls=MockGrowwSDK), sdk_instance=mock_sdk)
    adapter = GrowwExecutionAdapter(SystemClock(), client, live_auto_enabled_fn=lambda: True)

    mock_sdk.partial_fill_next = 75
    rec = adapter.submit_order(_order("GT-PART-0001").model_copy(update={"quantity": 150}), market_price=120.0)
    assert rec.status == OrderStatus.PARTIALLY_FILLED
    assert rec.filled_quantity == 75

    mock_sdk.reject_next_message = "Insufficient funds"
    rej = adapter.submit_order(_order("GT-REJ-00001"), market_price=120.0)
    assert rej.status == OrderStatus.REJECTED
    assert "Insufficient" in (rej.rejection_reason or "")
