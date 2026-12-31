# Groww Trade API Integration Notes

Inspected official documentation references:
- Python SDK overview: `https://groww.in/trade-api/docs/python-sdk`
- Orders: `https://groww.in/trade-api/docs/python-sdk/orders`
- Live Feed: `https://groww.in/trade-api/docs/python-sdk/feed`
- Historical Data: `https://groww.in/trade-api/docs/python-sdk/historical-data`
- Backtesting: `https://groww.in/trade-api/docs/python-sdk/backtesting`
- Live Data / Option Chain / Quotes: `https://groww.in/trade-api/docs/python-sdk/live-data`

## SDK Package
- Package: `growwapi` (official Python SDK on PyPI, supports Python 3.9+).
- Optional auth helper: `pyotp` for automated TOTP token generation.
- Instrument master CSV: `https://growwapi-assets.groww.in/instruments/instrument.csv`

## Authentication Flows
1. **Access Token**: `GrowwAPI(access_token)` — daily session token.
2. **API Key & Secret**: `GrowwAPI.get_access_token(api_key=..., secret=...)`
3. **TOTP Flow**: `POST https://api.groww.in/v1/token/api/access` with `key_type="totp"` and TOTP code generated from secret via `pyotp` (or SDK helper when available in installed version).

All secrets stay exclusively in environment variables / secrets manager. Logs pass through `SecretRedactionFilter`.

## Market Data & Symbol Conventions
- **Groww Symbols**:
  - Index / Equity: `NSE-NIFTY`, `NSE-RELIANCE`
  - Futures: `NSE-NIFTY-30Sep25-FUT`
  - Options: `NSE-NIFTY-30Sep25-24650-CE`
- **Instrument Master**: Used dynamically to resolve `exchange_token`, `trading_symbol`, `groww_symbol`, `lot_size`, `tick_size`, `strike_price`, `expiry_date`, and `instrument_type`. Nothing is hardcoded.

## Historical & Backtesting API Limits (Chunking Rules)
The `get_historical_candles(exchange, segment, groww_symbol, start_time, end_time, candle_interval)` endpoint (Backtesting API) returns `[timestamp, open, high, low, close, volume, open_interest]`:
- `1minute`, `2minute`, `3minute`, `5minute`: **max 30 days per request**
- `10minute`, `15minute`, `30minute`: **max 90 days per request**
- `1hour`, `4hour`, `1day`, `1week`, `1month`: **max 180 days per request**

Legacy range endpoint `/v1/historical/candle/range` has tighter limits (7d for 1m, 15d for 5m, 30d for 10m, ~3 months intraday depth). Our `HistoricalDataFetcher` automatically chunks requests conservatively and caches results to avoid duplicate downloads.

Derivative discovery sequence:
1. `get_expiries(exchange="NSE", underlying_symbol="NIFTY", year=YYYY, month=MM)`
2. `get_contracts(exchange="NSE", underlying_symbol="NIFTY", expiry_date="YYYY-MM-DD")`
3. `get_historical_candles(exchange="NSE", segment="FNO", groww_symbol=..., ...)`

## Important Historical Data Limitations
- **Historical Option Chain Snapshots**: Groww does NOT expose historical full option-chain snapshots with bid/ask depth.
- **Historical Greeks**: Groww exposes `get_option_chain()` and `get_greeks()` for **live** data only. Historical Greeks are NOT provided by the historical candles API.
- **Historical Bid/Ask**: Not present in historical OHLCV+OI candles.
- **Handling in this system**:
  - `DataCompletenessReport` runs before every replay and explicitly marks missing Greeks, missing bid/ask, missing contracts, and OHLC gaps.
  - Optional Black-Scholes *estimates* are strictly labeled `is_estimated=True` and never mixed silently with broker-observed Greeks.
  - Underlying signal testing works independently even when historical option candles are unavailable.

## Live Feed (`GrowwFeed`)
- `subscribe_ltp(instruments, on_data_received=...)`
- `subscribe_index_value(instruments, on_data_received=...)`
- Order update streaming via callback / polling fallback.
- Batch limit: up to **1,000 instruments** per feed connection.
- `feed.consume()` is blocking, so it runs inside a dedicated daemon thread / worker task.

## Order Management
- `place_order(...)` — includes `order_reference_id` (8–20 alphanumeric/hyphen chars for idempotency).
- `modify_order(...)`
- `cancel_order(...)`
- `get_order_list()` / order status
- `get_positions_for_user(segment=...)`
- `get_available_margin_details()`
