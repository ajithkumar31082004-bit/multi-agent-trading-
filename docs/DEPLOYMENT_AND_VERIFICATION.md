# Live Feeds, Supabase & Vercel Deployment Checklist

## 1. Environment Variables Summary

### Backend (`.env` on FastAPI / Python host)
- `FEED_PROVIDER=oanda` (`oanda` | `mt5` | `none`)
- `OANDA_API_TOKEN=...` (practice token), `OANDA_ACCOUNT_ID=...`, `OANDA_ENVIRONMENT=practice`
- `MT5_LOGIN=...`, `MT5_PASSWORD=...`, `MT5_SERVER=...`, `MT5_PATH=...`, `MT5_POLL_INTERVAL_MS=250`
- `SUPABASE_URL=https://<project-ref>.supabase.co`
- `SUPABASE_SERVICE_ROLE_KEY=...` (**backend only — never commit or expose to Vite**)
- `CORS_ALLOWED_ORIGINS=http://localhost:5173,https://<your-app>.vercel.app`

### Frontend (`dashboard/.env.local` & Vercel Project Env Vars)
- `VITE_TRADING_WS_URL=wss://<your-backend-host>/ws/trading` (local: `ws://127.0.0.1:8000/ws/trading`)
- `VITE_SUPABASE_URL=https://<project-ref>.supabase.co`
- `VITE_SUPABASE_ANON_KEY=...` (**public anon key only**)

> Never put `SUPABASE_SERVICE_ROLE_KEY`, `OANDA_API_TOKEN`, or `MT5_*` credentials in Vercel or any `VITE_*` variable.

---

## 2. Step-by-Step Verification Checklist

### A. OANDA v20 Practice Token Check
```bash
curl -sS -H "Authorization: Bearer $OANDA_API_TOKEN" \
  "https://api-fxpractice.oanda.com/v3/accounts/$OANDA_ACCOUNT_ID/summary" | jq '.account.id, .account.currency'
```
- Confirm HTTP `200` and a practice account ID (`101-...`).
- Check streaming endpoint emits `PRICE` / `HEARTBEAT` NDJSON lines:
```bash
curl -N -sS -H "Authorization: Bearer $OANDA_API_TOKEN" \
  "https://stream-fxpractice.oanda.com/v3/accounts/$OANDA_ACCOUNT_ID/pricing/stream?instruments=XAU_USD" | head -n 5
```

### B. Backend Tick Streaming into `/ws/trading`
```bash
.venv/bin/uvicorn xauusd_trading.streaming:create_streaming_app --factory --host 127.0.0.1 --port 8000
```
- Open `http://127.0.0.1:8000/health` and confirm:
  - `"feed_provider": "oanda"` (or `"mt5"`)
  - `"feed_health.connected": true`
  - `"supabase_enabled": true`
  - `"allowed_origins"` includes `http://localhost:5173` and `https://<your-app>.vercel.app`.
- Connect a WS client to `ws://127.0.0.1:8000/ws/trading`, send `{"type":"subscribe"}`, and verify:
  - Immediate `snapshot` frame arrives with all 6 agents + `vetoGate`.
  - Continuous `market_tick` frames stream with `{ symbol: "XAU/USD", bid, ask, spread, timestamp, source }`.

### C. Veto Gate Trigger Verification
- With the dashboard open (`http://localhost:5173` or `https://<your-app>.vercel.app`), click **Trigger News Veto** or **Trigger Spread Veto** (or send `{"type":"run_scenario","scenario":"veto_news_blackout"}`).
- Verify:
  - `VetoGateBanner` switches immediately to **rose** `VETO GATE TRIGGERED — EXECUTION HALTED` with `ruleId`, `reason`, `triggeredBy`, `observedValue` vs `threshold`, and UTC/local timestamp.
  - `AuditLog` appends a `VETO` severity row and `CRITICAL` `TRADE_ABORTED` row (expandable JSON payload drawer shows full rule output).

### D. Supabase Migration & Append-Only Trigger Test
1. Apply [`supabase/migrations/0001_trading_dashboard.sql`](../supabase/migrations/0001_trading_dashboard.sql) in the Supabase SQL Editor (or `supabase db push`).
2. Confirm rows appear in `public.audit_logs`, `public.agent_snapshots`, and `public.veto_gate_state` after running a scenario.
3. Verify database-enforced immutability (**both statements MUST fail with error `42501`**):
```sql
update public.audit_logs set summary = 'tampered' where seq = 1;
-- Expected: ERROR: public.audit_logs is append-only; UPDATE operations are prohibited.

delete from public.audit_logs where seq = 1;
-- Expected: ERROR: public.audit_logs is append-only; DELETE operations are prohibited.
```
4. Verify RLS blocks unauthenticated/client writes: attempting `INSERT` with the `anon` key must fail with RLS policy violation.

### E. Vercel Production Build & WSS Handshake Check
1. Local production build check:
```bash
cd dashboard
npm install
npm run typecheck
npm run build
```
2. Deploy `dashboard/` to Vercel (Root Directory = `dashboard`). Confirm `dashboard/vercel.json` is detected for SPA rewrites.
3. Set `VITE_TRADING_WS_URL=wss://<your-backend-host>/ws/trading`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` in Vercel Environment Variables and redeploy.
4. Open the production Vercel URL (`https://<your-app>.vercel.app`):
   - Confirm header connection pill transitions `CONNECTING` → `OPEN` with pulsing emerald dot and non-null `RTT` latency (proves TLS WSS handshake + CORS/Origin allowlist succeeded).
   - Confirm offline fallback works with `?mock=1` or the **Mock Stream** toggle.
