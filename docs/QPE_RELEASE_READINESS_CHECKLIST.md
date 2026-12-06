# QPE Release Readiness Checklist

**Document ID:** QPE-REL-008  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. Release Gate Classification
- **P0 (Release Blocker):** Must be resolved before staging acceptance or any user rollout.
- **P1 (Critical Before Real Users):** Must be resolved before onboarding external researchers.
- **P2 (Important Improvement):** Should be resolved in early post-staging hardening.

---

## 2. Staging & Production Readiness Gates

### A. Quantitative & Data Integrity
- [x] **[Verified]** Fix `backtesting/engine.py:102` `covariance_matrix(..., method="ledoit_wolf")` silent `TypeError` -> `1/N` fallback and remove bare `except Exception: pass` (`RISK-01`).
- [x] **[Verified]** Verify walk-forward optimization produces genuine non-equal weights and surfaces solver diagnostics.
- [x] **[Verified]** Execute analytical reference validation suite across core `backend/app/quant/` modules (Workstreams A–I; see `QPE_QUANTITATIVE_VALIDATION_REGISTRY.md`).
- [x] **[Verified]** Phase 5 institutional backtesting reliability: execution timing (`signal_t_minus_1_execute_t_close`), itemized Decimal costs, slippage/impact, liquidity warnings, CAGR/benchmark metrics, reproducibility metadata, and simulation/survivorship disclosures (`QPE_BACKTESTING_VALIDATION_REGISTRY.md`).
- [x] **[IMPLEMENTED AND INTEGRATED]** Market-data infrastructure (`adapters.py`, `cache.py`, `quality.py`, `adjustments.py`, `point_in_time.py`, `service.py`, `/market-data/providers`, `/market-data/datasets/{id}/provenance`, `MarketDataPage.tsx` loading/error/empty states). Live external vendor feed remains **NOT IMPLEMENTED** pending owner license.
- [ ] **[P1]** Add survivorship-bias & hypothetical-performance disclosures across Backtesting, Execution, and Reports UIs (`RISK-07`).

### B. Persistence & End-to-End Workflows
- [x] **[Verified]** Implement relational `portfolios` & `portfolio_allocations` tables, Alembic migration (`f6a7b8c9d0e1`), `/api/v1/portfolios` CRUD, and `PortfolioSetupPage` + `OverviewPage` persistence (`RISK-02`).
- [x] **[Verified]** Synchronize Alembic `expected_head` (`a7b8c9d0e1f2`) across `staging_preflight.py` and `.github/workflows/ci.yml`.
- [x] **[Verified locally]** Persist `institutional_reports` & `optimization_runs` (`a7b8c9d0e1f2`) with `dataset_hash`, `artifact_sha256`, and safe local artifact storage (`RISK-08`).

### C. Security & Access Control
- [x] **[Verified locally]** Implement JWT `jti` revocation on logout (`revoked_tokens`) and persistent append-only `audit_logs` table (`RISK-06`).
- [x] **[Verified locally]** Disable `init_db()` (`Base.metadata.create_all()`) when `APP_ENV=production` (`main.py`), relying strictly on `alembic upgrade head`.
- [x] **[Verified locally]** Verify server-side ownership isolation (403/404) on all user-owned resources (datasets, snapshots, portfolios, backtests, optimization runs, reports).
- [x] **[Verified]** Production fail-closed validation active for `JWT_SECRET_KEY >= 32` chars and `POSTGRES_PASSWORD` blacklist (`security.py`, `session.py`).
- [x] **[Verified]** Non-root container user `10001:10001` and `no-new-privileges:true` in `Dockerfile` / `docker-compose.yml`.

### D. Staging Infrastructure, TLS & Operations *(Requires Owner Approval)*
- [ ] **[P1]** Owner approves hosting provider, region, domain, and monthly budget.
- [ ] **[P1]** Provision upstream TLS 443 reverse proxy (Caddy / Cloudflare / ALB) with HTTP->HTTPS redirect and `X-Forwarded-Proto`.
- [ ] **[P1]** Configure `deploy.resources.limits` (`mem_limit`, `cpus`) for Chromium PDF and quant workers (`RISK-09`).
- [ ] **[P1]** Run `python -m app.ops.staging_preflight --env staging --staging-url https://<domain> --live-db-verified` and achieve `READY FOR STAGING DEPLOYMENT REVIEW`.

### E. Backup, Restore, Monitoring & Rollback
- [ ] **[P1 - Configured in CI; Live Evidence Pending]** Execute `alembic upgrade head` and `test_postgres_integration.py` against PostgreSQL 16 (configured in `.github/workflows/ci.yml`; skipped locally without Docker/PostgreSQL).
- [ ] **[P1]** **Execute and pass a live PostgreSQL restore drill** on staging (verify `alembic_version` and row counts).
- [ ] **[P1]** Configure centralized log forwarding (with `redact_sensitive_text()`) and uptime alerts on `/healthz` and `/api/v1/health`.
- [ ] **[P1]** Document and test rollback procedure (previous container image tag + `alembic downgrade` / DB snapshot restore).

### F. Code Hygiene & CI
- [x] **[Verified]** Update `Sidebar.tsx` footer from `v0.5.0` / `Session 09 UI` to `v1.0.0` / `Production UI` and add `ExecutionPage.tsx` simulated-research disclosure.
- [ ] **[P2]** Resolve all 54 `oxlint` warnings in `frontend/`.
- [x] **[Verified]** `frontend` build (`tsc -b && vite build`) and Vitest (`92/92`) pass.
