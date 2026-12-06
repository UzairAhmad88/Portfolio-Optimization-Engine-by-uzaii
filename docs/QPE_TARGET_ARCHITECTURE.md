# QPE Target Architecture

**Document ID:** QPE-ARCH-004  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. System Architecture Overview

QPE uses a decoupled three-tier containerized architecture (React SPA + Nginx Reverse Proxy → FastAPI + Pure-Python Quant Engine → PostgreSQL 16), with an upstream TLS 443 edge proxy for staging/production.

```
[Browser Client]
       │ HTTPS (443)
       ▼
[Upstream TLS Reverse Proxy (Caddy / Cloudflare / ALB)]  <-- Required in Staging/Prod
       │ HTTP (internal) + X-Forwarded-* headers
       ▼
[Frontend Container: Nginx 1.27 + React 19 / Vite 8 SPA] (Port 80)
       │ /api/* -> proxy_pass http://backend:8000/api/
       ▼
[Backend Container: FastAPI + Uvicorn (non-root UID 10001)] (Port 8000)
   ├── API Layer (/api/v1/*, Pydantic v2 validation, JWT + RBAC)
   ├── Service Layer (Orchestration, Ownership checks, Snapshots)
   ├── Quant Engine (backend/app/quant/*, backtesting/*, analytics/*)
   └── PDF Renderer (Headless Chromium + pypdf, bounded semaphore)
       │ SQLAlchemy 2.0 (psycopg v3, pool_size=10, max_overflow=20)
       ▼
[PostgreSQL 16 Container (quant_pgdata volume)] (Port 5432, internal/loopback only)
```

---

## 2. Layer-by-Layer Target Design

### 2.1 Frontend (`frontend/src/`)
- **Framework:** React 19, TypeScript, Vite 8, Lucide React.
- **Routing & Navigation:** 23 research workspaces in `Sidebar.tsx` / `App.tsx`, with `AuthPage` gate and `DatasetContext` + `PortfolioContext` (target addition to bind persistent portfolios across Optimization, Frontier, Backtesting, and Risk pages).
- **Hygiene Targets:** Audit and classify `oxlint` warnings, update stale `Sidebar.tsx` version label (`v0.5.0` → `v1.0.0` — **completed in Session 6**), and enforce simulated-research disclaimers on `ExecutionPage.tsx` (**completed in Session 6**) and backtest/report views.

### 2.2 Backend (`backend/app/`)
- **API Routers (`/api/v1`):** Expand existing 17 route files with `portfolio_routes.py` (`/portfolios` CRUD + versioning) and persisted report endpoints (`/reports` list/archive).
- **Concurrency & Scaling:** Keep fast deterministic math (`<2s`) in `run_in_threadpool`; introduce lightweight DB-backed async job tracking (`job_runs` or status column) only for workloads exceeding request timeouts (e.g. `>10,000` Monte Carlo paths, multi-asset vine copula backtests, large frontier sweeps). Avoid premature Celery/Redis/Kafka complexity until multi-worker horizontal scaling is required.

### 2.3 Quantitative Engine (`backend/app/quant/`, `backtesting/`, `analytics/`)
- Pure mathematical modules remain decoupled from FastAPI and SQLAlchemy.
- Every solver returns an explicit status (`CONVERGED`, `INFEASIBLE`, `ILL_CONDITIONED`, `FAILED`) and diagnostic warnings — **no silent `except Exception` fallbacks**.
- Fix `backtesting/engine.py` `covariance_matrix` call (`ledoit_wolf` shrinkage integration) and expose covariance estimator choice cleanly. *(Completed in Session 1; itemized costs, liquidity, timing, and benchmark analytics added in Session 5.)*

### 2.4 Market-Data Infrastructure (`backend/app/market_data/`)
- Retain `MarketDataProviderAdapter` abstraction (`adapters.py`).
- Add provider adapters (e.g., Tiingo / Polygon / EODHD / FRED for risk-free rates) behind explicit `ProviderCapabilities` flags, server-side API key env vars, local DB caching (`price_bars`), rate-limit backoff, and mandatory provenance fields (`provider`, `retrieved_at`, `adjustment_policy`, `tz`).
- Enforce `quality.py` 7-rule validation and SHA-256 `dataset_snapshots` before any reproducible backtest or optimization.

### 2.5 Database Schema Additions (Target Migration Design — Pending Owner Approval)
Existing 12 tables remain intact (`alembic` head `e5f6a7b8c9d0`). Proposed additive tables for Stage 1 & Stage 6:
1. **`portfolios`**: `id (PK)`, `user_id (FK users.id)`, `dataset_id (FK datasets.id)`, `name`, `description`, `constraints_json`, `version`, `created_at`, `updated_at`.
2. **`portfolio_allocations`**: `id (PK)`, `portfolio_id (FK portfolios.id CASCADE)`, `ticker`, `market`, `target_weight`, `min_weight`, `max_weight`.
3. **`optimization_runs`**: `id (PK)`, `user_id (FK)`, `portfolio_id (FK nullable)`, `dataset_id (FK)`, `snapshot_id (FK nullable)`, `objective`, `solver_status`, `weights_json`, `metrics_json`, `warnings_json`, `created_at`.
4. **`institutional_reports`**: `id (PK)`, `user_id (FK)`, `backtest_id (FK)`, `experiment_id (FK nullable)`, `report_type`, `title`, `payload_sha256`, `pdf_path` or metadata, `created_at`.
5. **`audit_logs`**: `id (PK)`, `user_id (FK nullable)`, `action`, `resource_type`, `resource_id`, `ip_address`, `status`, `details_json`, `created_at`.

*Important:* Production startup must rely solely on `alembic upgrade head` in `entrypoint.sh`; remove `Base.metadata.create_all()` from `main.py` when `APP_ENV=production`.

### 2.6 Security & Governance
- **Auth:** `bcrypt` (12 rounds), `pyjwt` HS256 with `jti` claim + server-side revocation table/cache on logout, `AUTH_REQUIRED=true` strictly enforced in production.
- **Isolation:** Every dataset, snapshot, portfolio, backtest, experiment, and report query filters by `user_id == current_user.id` (unless `role == "admin"`).
- **Network:** PostgreSQL (`5432`) and Backend (`8000`) never exposed directly on public interfaces; Nginx (`80`) sits behind TLS 443 edge proxy with `X-Forwarded-Proto` validation and edge rate limiting.

### 2.7 Deployment & Operations
- Enforce container `mem_limit` / `cpus` in production Compose overlay (protecting against Chromium/NumPy OOM).
- Automated daily encrypted `pg_dump` + off-host replication + scheduled restore verification drill.
- Structured JSON logging with `redact_sensitive_text()` + centralized log aggregation and uptime alerting on `/healthz` and `/api/v1/health`.
