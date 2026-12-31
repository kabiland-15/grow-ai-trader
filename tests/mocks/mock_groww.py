"""Complete Mock Groww API SDK for safe offline integration & execution testing."""

from __future__ import annotations

import uuid
from typing import Any


class MockGrowwSDK:
    EXCHANGE_NSE = "NSE"
    SEGMENT_CASH = "CASH"
    SEGMENT_FNO = "FNO"
    VALIDITY_DAY = "DAY"
    ORDER_TYPE_LIMIT = "LIMIT"
    ORDER_TYPE_MARKET = "MARKET"
    TRANSACTION_TYPE_BUY = "BUY"
    TRANSACTION_TYPE_SELL = "SELL"
    PRODUCT_MIS = "MIS"

    def __init__(self) -> None:
        self.orders: dict[str, dict[str, Any]] = {}
        self.positions: list[dict[str, Any]] = []
        self.available_cash: float = 250_000.0
        self.timeout_next_place: bool = False
        self.timeout_order_actually_executed: bool = True
        self.partial_fill_next: int | None = None
        self.reject_next_message: str | None = None
        self.place_order_calls: int = 0
        self.candle_calls: int = 0

    @classmethod
    def get_access_token(cls, api_key: str, secret: str | None = None, totp: str | None = None) -> str:
        return f"mock-token-{api_key[:4]}-safe"

    def get_expiries(self, exchange: str, underlying_symbol: str, year: int, month: int) -> dict[str, Any]:
        return {"payload": {"expiries": [f"{year}-{month:02d}-20", f"{year}-{month:02d}-27"]}}

    def get_contracts(self, exchange: str, underlying_symbol: str, expiry_date: str) -> dict[str, Any]:
        return {
            "payload": {
                "contracts": [
                    f"NSE-{underlying_symbol}-20Nov25-24500-CE",
                    f"NSE-{underlying_symbol}-20Nov25-24500-PE",
                ]
            }
        }

    def get_historical_candles(
        self,
        exchange: str,
        segment: str,
        groww_symbol: str,
        start_time: str,
        end_time: str,
        candle_interval: str,
    ) -> dict[str, Any]:
        self.candle_calls += 1
        return {
            "payload": {
                "candles": [
                    ["2025-11-20 09:15:00", 24500.0, 24520.0, 24490.0, 24510.0, 12000, 150000],
                    ["2025-11-20 09:20:00", 24510.0, 24535.0, 24505.0, 24530.0, 15000, 154000],
                ]
            }
        }

    def get_quote(self, exchange: str, segment: str, trading_symbol: str) -> dict[str, Any]:
        return {"payload": {"last_price": 125.5, "bid_price": 125.0, "offer_price": 126.0, "volume": 5000}}

    def get_option_chain(self, exchange: str, underlying: str, expiry_date: str) -> dict[str, Any]:
        return {
            "payload": {
                "underlying_ltp": 24500.0,
                "option_chain": {
                    "24500": {
                        "CE": {
                            "trading_symbol": f"{underlying}25N2024500CE",
                            "groww_symbol": f"NSE-{underlying}-20Nov25-24500-CE",
                            "ltp": 120.0,
                            "bid_price": 119.5,
                            "offer_price": 120.5,
                            "volume": 5000,
                            "open_interest": 100000,
                            "lot_size": 75,
                            "greeks": {"delta": 0.52, "gamma": 0.002, "theta": -18.5, "vega": 11.2, "iv": 0.14},
                        }
                    }
                },
            }
        }

    def place_order(self, **kwargs: Any) -> dict[str, Any]:
        self.place_order_calls += 1
        ref = kwargs.get("order_reference_id", f"REF-{uuid.uuid4().hex[:8]}")
        qty = int(kwargs["quantity"])

        if self.reject_next_message:
            msg = self.reject_next_message
            self.reject_next_message = None
            oid = f"GRW-{uuid.uuid4().hex[:10].upper()}"
            self.orders[oid] = {
                "groww_order_id": oid,
                "order_reference_id": ref,
                "trading_symbol": kwargs["trading_symbol"],
                "order_status": "REJECTED",
                "quantity": qty,
                "filled_quantity": 0,
                "average_fill_price": None,
                "remark": msg,
            }
            return {"payload": self.orders[oid]}

        oid = f"GRW-{uuid.uuid4().hex[:10].upper()}"
        filled = self.partial_fill_next if self.partial_fill_next is not None else qty
        status = "PARTIALLY_FILLED" if filled < qty else "EXECUTED"
        self.partial_fill_next = None

        rec = {
            "groww_order_id": oid,
            "order_reference_id": ref,
            "trading_symbol": kwargs["trading_symbol"],
            "segment": kwargs.get("segment", "FNO"),
            "transaction_type": kwargs.get("transaction_type", "BUY"),
            "order_type": kwargs.get("order_type", "LIMIT"),
            "product": kwargs.get("product", "MIS"),
            "order_status": status,
            "quantity": qty,
            "filled_quantity": filled,
            "average_fill_price": float(kwargs.get("price") or 120.0),
        }

        if self.timeout_next_place:
            self.timeout_next_place = False
            if self.timeout_order_actually_executed:
                # Simulate order actually reaching Groww even though HTTP timed out
                self.orders[oid] = rec
            raise TimeoutError("Simulated network read timeout from Groww")

        self.orders[oid] = rec
        return {"payload": rec}

    def modify_order(self, groww_order_id: str, segment: str, **kwargs: Any) -> dict[str, Any]:
        rec = self.orders[groww_order_id]
        rec.update({k: v for k, v in kwargs.items() if v is not None})
        return {"payload": rec}

    def cancel_order(self, groww_order_id: str, segment: str) -> dict[str, Any]:
        rec = self.orders[groww_order_id]
        rec["order_status"] = "CANCELLED"
        return {"payload": rec}

    def get_order_list(self, timeout: int = 5) -> dict[str, Any]:
        return {"payload": {"order_list": list(self.orders.values())}}

    def get_positions_for_user(self, segment: str | None = None) -> dict[str, Any]:
        return {"payload": {"positions": list(self.positions)}}

    def get_available_margin_details(self) -> dict[str, Any]:
        return {
            "payload": {
                "clear_cash": self.available_cash,
                "net_margin_used": 0.0,
                "fno_margin_details": {"option_buy_balance_available": self.available_cash},
            }
        }
