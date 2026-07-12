# Restaurant/Cafe Management SaaS

Production-minded starter architecture for a Tunisia-focused multi-tenant Restaurant/Cafe Management SaaS.

## Stack

- Backend: FastAPI, SQLAlchemy 2 async, PostgreSQL, JWT
- Frontend: Next.js App Router, TypeScript
- Tenancy: single PostgreSQL database, tenant-pooled tables, mandatory `tenant_id` on every tenant-owned table

## Security Model

- Every tenant-owned table carries `tenant_id`.
- Tenant-owned relationships use composite foreign keys such as `(tenant_id, worker_id)` to prevent cross-tenant references.
- API requests resolve a tenant from `X-Tenant-Slug` or subdomain before tenant data is queried.
- PostgreSQL Row Level Security policies in `backend/app/db/schema.sql` enforce `tenant_id = current_setting('app.current_tenant')` and use `FORCE ROW LEVEL SECURITY` on tenant-owned tables.
- JWTs include `tenant_id`, `actor_type`, and `role`; admin routes reject worker tokens.
- Public QR menu routes require tenant context and can validate a per-table secure QR token.
- Public order placement is idempotent with `client_order_id`; manager verification atomically decrements stock and applies the Tunisian 1 TND Timbre Fiscal per bill.
- The customer menu stores unsent orders in IndexedDB (with a `localStorage` fallback) and retries them when the browser comes back online.

## Production Operations Added

- Public QR clients must first call `POST /public/table/{table_number}/session` with a QR token and client fingerprint.
- `POST /public/table/{table_number}/orders` creates `pending_verification` orders only; no kitchen queue exposure or stock decrement happens before approval.
- `POST /orders/{id}/verify` is manager-authenticated and atomically moves the order to `pending`, decrements stock, and emits a kitchen event hint.
- `PATCH /orders/{id}/items` handles quantity changes, cancellations, and swaps with stock returns before cooking and `stock_adjustments(reason='waste')` after cooking.
- `POST /orders/{id}/split` computes split invoices with proportional TVA/FODEC and one 1.000 TND tax stamp per sub-invoice.
- `POST /orders/{id}/receipt/print` writes an ESC/POS 58mm/80mm receipt payload to the resilient print queue.
- `GET /kitchen/stream` emits SSE KDS payloads for verified active orders, including elapsed-time urgency, cooking instructions, and audio alert configuration.
- `POST /kitchen/orders/{id}/ready` atomically marks a verified order as served; offline KDS actions persist in IndexedDB and replay after reconnection.
- `POST /workers/clock-in/override` records severe manager override events for geofence failures and stores suspicious device flags.
- `GET /api/insights/active` generates tenant-scoped rush pricing, slow-stock liquidation, and item-pairing recommendations from live telemetry.
- `POST /api/insights/{id}/apply` applies time-bounded table minimums, flash pricing, or guest-menu upsells in one transaction.
- `GET /tables/service-grid` returns a BSSID-verified live table matrix for the high-contrast server terminal at `/server`.
- PostgreSQL RLS is enabled and forced on `ai_growth_insights` and `event_calendars`, with tenant indexes and tenant-bound write checks.

## Tests

Backend unit tests:

```powershell
cd backend
.\.venv\Scripts\python -m pytest
```

PostgreSQL-free weekend rush simulation (runs from the repository root):

```powershell
python tests\run_ultra_field_test.py
```

The standalone field test validates production RLS/API constants, AI insight races,
BSSID lockout, five-client SSE fan-out, concurrent tax/print processing, transaction
rollback, and idempotent IndexedDB replay without requiring Docker or PostgreSQL.

`tests/test_live_cafe_simulation.py` runs a full async `httpx.AsyncClient` Café du Lac scenario when PostgreSQL is reachable through `SAS_DATABASE_URL`; it skips cleanly on machines without a local database.

## Local Development

1. Start PostgreSQL:

   ```powershell
   docker compose up -d postgres
   ```

2. Apply the schema:

   ```powershell
   psql "postgresql://sas:sas@localhost:5432/sas" -f backend/app/db/schema.sql
   ```

3. Optional demo data:

   ```powershell
   psql "postgresql://sas:sas@localhost:5432/sas" -f backend/app/db/seed_demo.sql
   ```

   Demo tenant: `demo`
   Demo manager: `manager@demo.tn` / `Admin123!`
   Demo QR path: `/table/1?qr_token=demo-table-1-secure-token-please-rotate`

4. Backend:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -e .[dev]
   uvicorn app.main:app --reload --port 8000
   ```

5. Frontend:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

Use `X-Tenant-Slug: <tenant-slug>` in API requests, or visit the frontend through a subdomain in production.
