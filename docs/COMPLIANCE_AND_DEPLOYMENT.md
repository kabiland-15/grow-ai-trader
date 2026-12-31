# SEBI / NSE Compliance & Deployment Assessment

## 1. Can Groww's Strategy Editor Host This Platform?
**No.** Groww's Trade API does not provide a general-purpose cloud container hosting environment capable of running:
- Persistent MySQL 8 + Redis databases
- Long-running FastAPI + WebSocket backend & React dashboard
- Historical market replay & Parquet dataset caching
- Multi-agent LLM research workers (Tauric TradingAgents)

**Recommended Deployment Topology**: Self-hosted cloud VM (AWS EC2 Mumbai `ap-south-1`, GCP `asia-south1`, DigitalOcean BLR1, or equivalent low-latency Indian region) running Docker Compose with a **dedicated static public IPv4 address**.

## 2. SEBI / NSE Retail Algorithmic Trading Compliance Checklist
Before enabling `LIVE_AUTO`:
- [ ] **Static Public IPv4 Whitelisting**: Register primary (and optional backup) static public IPv4 address in the Groww Developer Console (`groww.in/trade-api/api-keys`). Route all outbound Groww API traffic through this IP.
- [ ] **IP Change Frequency**: Avoid frequent IP changes (exchange compliance restricts IP updates, typically once per week under normal rules).
- [ ] **Order-Per-Second (OPS) Limits**: Keep client-side rate limiting strictly below unregistered retail thresholds (<= 10 OPS; our default rate limiter is capped lower and configurable).
- [ ] **Daily Session Handshake**: Rotate/refresh Groww access token daily per broker/exchange mandate.
- [ ] **Explicit Operator Activation**: `LIVE_AUTO` stays disabled (`ENABLE_LIVE_AUTO=false`) on every deploy. Operator must explicitly confirm risk limits, broker auth, static IP, and compliance checklist via authenticated API/UI action.
- [ ] **Audit Trail**: Maintain append-only `audit_logs` and `order_events` with timestamps, unique `order_reference_id`, strategy version, risk decision rationale, and reconciliation snapshots.
- [ ] **No Unverified Third-Party Signals**: Do not redistribute or execute third-party black-box signals via personal API keys without appropriate SEBI/exchange registration.

## 3. Process Separation (Production)
- **Critical Execution Process**: FastAPI execution core / live feed worker (minimal memory, pinned CPU, auto-restart, healthchecks).
- **Research Worker**: Tauric TradingAgents / LLM calls isolated so slow or failing LLM requests never stall order execution or risk monitoring.
- **Dashboard Frontend**: Static React build served via Nginx / Caddy with HTTPS (TLS 1.3).
- **Persistence**: MySQL 8 with daily automated `mysqldump` backups + Redis with AOF persistence.

## 4. Production Security Checklist
- Store secrets in a cloud secrets manager (AWS Secrets Manager / GCP Secret Manager / Vault) — never commit `.env`.
- Enforce HTTPS/WSS everywhere behind reverse proxy.
- Use strong random `JWT_SECRET_KEY` and password hashing (`scrypt`/`pbkdf2`).
- Restrict MySQL and Redis to internal Docker network only (no public ports).
- Rotate API logs and enable structured JSON log forwarding with automatic secret redaction.
- Alert operator immediately via Telegram/Slack/Webhook on reconciliation failure, kill switch activation, stale market data, or repeated order rejections.
