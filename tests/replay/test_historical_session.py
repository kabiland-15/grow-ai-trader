from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from tests.mocks.mock_groww import MockGrowwSDK

from trader.api.app import create_app
from trader.api.state import AppState
from trader.market_data.groww_auth import GrowwAuthManager
from trader.market_data.groww_client import GrowwClientWrapper
from trader.market_data.instrument_master import InstrumentMaster
from trader.replay.historical_session import (
    load_historical_replay_session,
    parse_option_groww_symbol,
)

IST = ZoneInfo("Asia/Kolkata")


class SessionMockGrowwSDK(MockGrowwSDK):
    def get_expiries(self, exchange: str, underlying_symbol: str, year: int, month: int) -> dict:
        return {"payload": {"expiries": ["2025-11-20", "2025-11-27"]}}

    def get_contracts(self, exchange: str, underlying_symbol: str, expiry_date: str) -> dict:
        contracts = []
        for strike in (24400, 24450, 24500, 24550, 24600):
            contracts.append(f"NSE-{underlying_symbol}-20Nov25-{strike}-CE")
            contracts.append(f"NSE-{underlying_symbol}-20Nov25-{strike}-PE")
        contracts.append(f"NSE-{underlying_symbol}-20Nov25-FUT")
        return {"payload": {"contracts": contracts}}

    def get_historical_candles(
        self,
        exchange: str,
        segment: str,
        groww_symbol: str,
        start_time: str,
        end_time: str,
        candle_interval: str,
    ) -> dict:
        self.candle_calls += 1
        start = datetime(2025, 11, 20, 9, 15, tzinfo=IST)
        candles = []
        price = 24500.0 if "CE" not in groww_symbol and "PE" not in groww_symbol else 120.0
        for i in range(30):
            ts = start + timedelta(minutes=5 * i)
            o = price
            c = price + (1.5 if i % 2 == 0 else -0.8)
            candles.append(
                [
                    ts.strftime("%Y-%m-%dT%H:%M:%S"),
                    o,
                    max(o, c) + 2,
                    min(o, c) - 2,
                    c,
                    1500 + i * 10,
                    100000 if segment == "FNO" else None,
                ]
            )
            price = c
        return {"payload": {"candles": candles}}


def test_parse_option_groww_symbol():
    parsed = parse_option_groww_symbol("NSE-NIFTY-20Nov25-24500-CE")
    assert parsed is not None
    assert parsed["strike_price"] == 24500.0
    assert parsed["option_type"] == "CE"
    assert parse_option_groww_symbol("NSE-NIFTY-20Nov25-FUT") is None


def test_load_historical_replay_session_builds_fact_candles(test_settings, tmp_path):
    mock_sdk = SessionMockGrowwSDK()
    client = GrowwClientWrapper(
        test_settings,
        GrowwAuthManager(test_settings, sdk_cls=SessionMockGrowwSDK),
        sdk_instance=mock_sdk,
    )
    master = InstrumentMaster()
    candles, snaps, loaded_master = load_historical_replay_session(
        settings=test_settings,
        client=client,
        instrument_master=master,
        cache_dir=str(tmp_path),
        trading_date="2025-11-20",
        interval="5minute",
    )
    assert len(candles) == 30
    assert all(c.provenance.value == "HISTORICAL_FACT" for c in candles)
    assert snaps
    assert all(s.provenance.value == "HISTORICAL_FACT" for s in snaps)
    assert loaded_master.get_by_groww_symbol("NSE-NIFTY-20Nov25-24500-CE") is not None
    assert mock_sdk.candle_calls >= 2


def test_replay_session_api_uses_historical_when_requested(test_settings, test_config):
    mock_sdk = SessionMockGrowwSDK()
    state = AppState(settings=test_settings, config=test_config)
    state.groww_client = GrowwClientWrapper(
        test_settings,
        GrowwAuthManager(test_settings, sdk_cls=SessionMockGrowwSDK),
        sdk_instance=mock_sdk,
    )
    app = create_app(app_state=state)
    client = TestClient(app)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "operator", "password": "testpassword"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    created = client.post(
        "/api/v1/replay/session",
        headers=headers,
        json={
            "trading_date": "2025-11-20",
            "interval": "5minute",
            "data_source": "historical",
            "use_ai_filter": False,
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["trading_date"] == "2025-11-20"
    assert body["data_provenance"]["is_synthetic"] is False
    assert body["total_candles"] == 30

    ran = client.post("/api/v1/replay/run", headers=headers)
    assert ran.status_code == 200
    assert ran.json()["state"] == "COMPLETED"
    assert ran.json()["data_provenance"]["is_synthetic"] is False
