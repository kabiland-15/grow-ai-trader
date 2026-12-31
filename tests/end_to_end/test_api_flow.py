from __future__ import annotations

from fastapi.testclient import TestClient

from trader.api.app import create_app
from trader.api.state import AppState


def test_end_to_end_api_auth_replay_killswitch_and_live_gate(test_settings, test_config):
    state = AppState(settings=test_settings, config=test_config)
    app = create_app(app_state=state)
    client = TestClient(app)

    # Unauthenticated access rejected
    assert client.get("/api/v1/overview").status_code == 401

    # Public health OK
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["mode"] == "HISTORICAL_REPLAY"
    assert h.json()["live_auto_enabled"] is False

    # Authenticate
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "operator", "password": "testpassword"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # LIVE_AUTO activation MUST be refused when ENABLE_LIVE_AUTO=false
    live_res = client.post(
        "/api/v1/trading/live/activate",
        headers=headers,
        json={
            "confirmed_risk_limits": True,
            "confirmed_static_ip": True,
            "confirmed_compliance": True,
            "confirmed_broker_auth": True,
        },
    )
    assert live_res.status_code == 403

    # Replay session lifecycle
    rep = client.post("/api/v1/replay/run", headers=headers)
    assert rep.status_code == 200
    assert rep.json()["state"] == "COMPLETED"
    assert rep.json()["progress_pct"] == 100.0

    comp = client.post("/api/v1/replay/compare", headers=headers)
    assert comp.status_code == 200
    assert "strategy_only" in comp.json()

    # Kill switch activate + reset + audit log recorded
    ks = client.post(
        "/api/v1/risk/kill-switch/activate",
        headers=headers,
        json={"reason": "E2E drill"},
    )
    assert ks.status_code == 200
    assert ks.json()["status"]["active"] is True

    audits = client.get("/api/v1/audit/logs", headers=headers)
    assert audits.status_code == 200
    actions = [a["action"] for a in audits.json()["logs"]]
    assert "KILL_SWITCH_ACTIVATED" in actions
