# QPE Project Maturity Scorecard

**Document ID:** QPE-SCORE-002  
**Audit Date:** 2026-12-05  
**Scope:** Independent Engineering Completeness & Real-World Operational Readiness  

---

## 1. Scoring Methodology

Per Section 4 of the audit charter, two strictly separate scores are reported:
- **Score A — Engineering Implementation Completeness (Weighted 0–100%):** Measures how much of the target quantitative research platform is genuinely built, connected end-to-end, and mathematically sound in code.
- **Score B — Real-World Operational Readiness (0–100%):** Measures readiness for external staging/production users (live infrastructure, TLS, automated backups & verified restores, monitoring, incident response, live data provenance).

A passing CI build or local test run does **not** grant operational readiness credit.

---

## 2. Score A: Engineering Implementation Completeness (Weighted Scorecard)

| Dimension | Weight | Score (0–10) | Weighted Points | Evidence & Rationale | Missing Work / Biggest Risks | Path to 10/10 |
|---|---:|---:|---:|---|---|---|
| Product requirements and user workflows | 8% | 6.5 | 5.20 | 23 functional views exist; auth, CSV upload, optimization, backtesting, research lab, and reports preview work. | Core workflow breaks at **Save/Retrieve Portfolio** (no DB persistence) and saving standalone optimization/attribution/copula runs. | Add persistent `portfolios` CRUD, saved research runs, and clear persona-driven workflows. |
| Frontend and UX | 8% | 7.0 | 5.60 | Clean React 19 + TypeScript UI; 23 routed views; loading/error/empty states on major pages; `tsc -b && vite build` clean. | Sidebar shows stale `v0.5.0` / `Session 09 UI`; 54 `oxlint` warnings; `ExecutionPage` lacks simulation disclaimer; no destructive confirmation dialogs on all delete actions. | Fix stale metadata, resolve 54 `oxlint` warnings, add execution disclaimer, unify light/institutional visual polish & confirmations. |
| Backend architecture and APIs | 8% | 7.5 | 6.00 | Clean FastAPI `/api/v1` router structure (17 route files), Pydantic v2 contracts, threadpool offloading for CPU work, global exception handler. | Missing `/portfolios` CRUD; missing `/reports` persistence/listing endpoint; long-running Monte Carlo/backtests run synchronously in request threads. | Add portfolio CRUD, report persistence APIs, and async job queue/status polling for heavy workloads. |
| Database and persistence | 10% | 6.5 | 6.50 | 12 normalized tables, Alembic 10-migration linear history (`e5f6a7b8c9d0`), PostgreSQL 16 + SQLite fallback, SHA-256 `dataset_snapshots`. | **No `portfolios` or `portfolio_allocations` tables**; no `audit_logs` table; no persisted `institutional_reports` table; `init_db()` `create_all` runs alongside Alembic. | Add `portfolios`, `portfolio_allocations`, `optimization_runs`, `institutional_reports`, `audit_logs` via Alembic; remove `create_all` in prod. |
| Market-data quality and provenance | 12% | 6.0 | 7.20 | Strong CSV validator (`quality.py`: 7 DQ rules, never silently forward-fills), US/PSX exchange calendars, corporate actions table, SHA-256 snapshots. | **Only `CSVUploadAdapter` exists**; zero live/external data provider integrations; survivorship bias & delisted-asset metadata not enforced for user CSVs. | Implement provider adapters (e.g., Polygon/Tiingo/EODHD/FRED), vendor provenance metadata, FX rate tables, and survivorship warnings. |
| Quantitative mathematics and validation | 16% | 7.0 | 11.20 | Extensive library in `backend/app/quant/` (Markowitz SLSQP, Black-Litterman, HRP/ERC, Robust, Copulas, Almgren-Chriss, HMM, Brinson, CSCV/PBO/DSR). | **P0 bug:** `backtesting/engine.py:102` passes invalid `method="ledoit_wolf"` to `covariance_matrix()`, causing silent `TypeError` -> `1/N` fallback! Need analytical/reference benchmark tests across all 21 quant modules. | Fix `ledoit_wolf` call & remove silent `except Exception: pass`; add independent analytical reference validation tests per module. |
| Backtesting and model validation | 12% | 6.0 | 7.20 | Chronological loop, bps transaction costs & slippage, drift accounting, CSCV/PBO/DSR overfitting diagnostics in `analytics/overfitting.py`. | **Walk-forward optimization is broken** (silently falls back to equal weight due to `covariance_matrix` `TypeError`); no survivorship-bias/delisting controls; no corporate-action price adjustment inside backtest loop. | Fix walk-forward solver, fail loudly on solver errors, integrate PIT corporate actions and survivorship warnings. |
| Security and access control | 10% | 7.5 | 7.50 | Fail-closed prod validation (`JWT_SECRET_KEY >=32 chars`, `POSTGRES_PASSWORD` blacklist), `bcrypt` (12 rounds), HttpOnly cookie + Bearer JWT, dataset ownership checks, security headers, secret redaction. | In-memory `LoginRateLimiter` (not distributed); no JWT revocation/logout blocklist; no `audit_logs` table; `AUTH_REQUIRED=false` bypass env var exists. | Add token revocation/refresh, persistent `audit_logs`, Redis-backed rate limiting (when scaled), and CSRF check for cookie-auth mutating calls. |
| Testing and CI/CD | 6% | 8.0 | 4.80 | 737 backend tests (pytest + Postgres integration in CI), 92 frontend Vitest tests, Docker Compose CI smoke test + headless Chromium PDF verification. | `backtesting/engine.py` bug escaped existing tests (proving test assertions did not verify non-equal walk-forward weights); no E2E browser Playwright suite in CI. | Add strict numerical regression tests (verify walk-forward != 1/N) and end-to-end Playwright workflow tests. |
| Deployment, monitoring and recovery | 6% | 5.5 | 3.30 | Hardened Dockerfiles (non-root `10001`), `docker-compose.yml` loopback bindings, `staging_preflight.py` (25 checks), health endpoints. | **Zero external infrastructure provisioned**; no automated `pg_dump` backup daemon; no verified restore drill; no centralized metrics/Prometheus/alerting; no edge TLS proxy deployed. | Provision staging with TLS 443 proxy, automated encrypted backups, verified restore drill, and centralized logging/alerting. |
| Documentation and maintainability | 4% | 7.5 | 3.00 | Extensive stage/session docs (`docs/STAGE_32..34`, `OPERATIONS_RUNBOOK.md`, `MASTER_PLAN.md`), clear docstrings in quant modules. | Docs scattered across ~100 stage/session files with some stale claims; `Sidebar.tsx` version mismatch. | Consolidate canonical architecture/ops docs (this 9-doc suite) and prune/archive stale session claims. |
| **TOTAL (Score A)** | **100%** | — | **67.50 / 100** | **67.5% Engineering Implementation Completeness** | — | — |

---

## 3. Score B: Real-World Operational Readiness

| Readiness Gate | Status | Score (0–10) | Evidence |
|---|---|---:|---|
| External Staging/Production Infrastructure & TLS | Not provisioned (`staging_preflight.py`: `BLOCKED`) | 1.0 | `D3_LIVE_EXTERNAL_TLS_VERIFIED: BLOCKED`, `A3_DOCKER_CLI_AVAILABLE: BLOCKED` on local host. |
| Automated Backups & Verified Restore Drill | Not implemented (`WARNING` in preflight) | 2.0 | Manual `pg_dump`/`pg_restore` documented in runbook; zero automated backup schedule or restore verification test. |
| Live Market-Data Supply & Licensing | Not implemented | 2.0 | `CSVUploadAdapter` only; no licensed external data feed. |
| Monitoring, Alerting & Log Aggregation | Not implemented (`WARNING` in preflight) | 2.5 | `/healthz` and `/api/v1/health` exist; no Prometheus/Grafana/alerting/centralized logs. |
| Core Quantitative & Persistence Integrity | Blocked by P0 defects | 4.5 | Missing `portfolios` DB table; walk-forward `ledoit_wolf` silent fallback bug. |
| Security & Multi-User Governance | Partially ready | 6.5 | Fail-closed secrets & bcrypt/JWT solid; lacks audit trail table, token revocation, and edge WAF/rate-limiting. |

**Score B — Real-World Operational Readiness:** **31.0%** (Weighted average of operational gates; **NOT READY** for external production users until P0/P1 blockers and staging/restore drills are completed).
