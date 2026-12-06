# QPE Refined Project Roadmap

**Document ID:** QPE-ROADMAP-007  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. Stage Dependency Order & Estimates

Stages are ordered by dependency and real-world financial-data impact (Section 15). Effort estimates are engineering estimates (1 engineer-day ≈ 6–8 focused hours), not delivery promises.

| Stage | Title | Priority | Est. Effort | Dependencies | Quick Win vs Architectural |
|---|---|---|---:|---|---|
| **Stage 0** | Verified Technical Audit & Baseline *(Completed)* | P0 | Done | None | Audit baseline |
| **Stage 3A** | **Phase 1 P0 Hotfix: Walk-Forward Engine & Fail-Loud** *(Completed)* | **P0** | Done | Stage 0 | Completed (Session 1) |
| **Stage 1** | **Phase 2: Persistent Portfolios, Allocations & Dashboard** *(Completed)* | P0 | Done | Stage 0 | Completed (Session 2) |
| **Stage 2** | **Phase 4 / 4.1: Market-Data Infrastructure & Integration Audit** *(Completed)* | P1 | Done | Stage 1 | **IMPLEMENTED AND INTEGRATED** (Session 4 / 4.1 — CSV active; live vendor awaits owner license) |
| **Stage 3B** | **Phase 3: Quantitative Reference Validation Suite** *(Completed)* | P1 | Done | Stage 3A | Completed (Session 3 — Workstreams A–I) |
| **Stage 4** | **Phase 5: Backtesting Realism & Bias Controls** *(Completed)* | P1 | Done | Stage 3A, Stage 2 | Completed (Session 5 — timing, itemized costs, liquidity, benchmark metrics, reproducibility & disclosures) |
| **Stage 5** | **Phase 6 Quick Wins: Execution Disclosure & Sidebar v1.0.0** *(Completed)* | P1–P2 | Done | Stage 1 | Completed (Session 6 — `ExecutionPage` disclosure, `Sidebar` `v1.0.0`, `oxlint` audit) |
| **Stage 6** | **Phase 6: Optimization & Institutional Report Persistence** *(Completed)* | P1 | Done | Stage 1 | Completed (Session 6 — `optimization_runs`, `institutional_reports`, safe local artifact storage) |
| **Stage 7** | **Phase 6 & 7: Security Hardening, Audit Logging & Operational Readiness** *(Completed locally; staging infra pending)* | P1 | In Progress | Stage 1, Stage 6 | `revoked_tokens` (`jti`), `audit_logs`, `pg_backup_restore.sh`, runbooks, single-exec optimization, secure prod cookies; live PG/backup drill awaits staging |
| **Stage 8** | Controlled Staging Provisioning & Acceptance | P1 | 3–5 days | Stage 7 + **Owner Approval** | Gated on Owner Infrastructure Approval |
| **Stage 9** | Production Release Readiness & Controlled Launch | P1 | 2–3 days | Stage 8 + **Owner Approval** | Gated on Release Gate Sign-off |

---

## 2. Detailed Stage Breakdown

### Stage 0 — Verified Technical Audit *(Completed)*
- **Objective:** Establish verified repository state, 23-page/17-router/12-table inventory, maturity scores, and risk register.
- **Completion Evidence:** `QPE_CURRENT_STATE_AUDIT.md`, `QPE_PROJECT_MATURITY_SCORECARD.md`, pytest/vitest/build/preflight execution.

### Stage 3A — Immediate P0 Hotfix: Walk-Forward Engine & Fail-Loud Solvers
- **Objective:** Fix `backtesting/engine.py:102` `covariance_matrix(..., method="ledoit_wolf")` `TypeError` and eliminate silent `except Exception: pass` fallbacks.
- **Existing:** `robust_optimization.py` shrinkage, `optimization.py` SLSQP solvers.
- **Missing:** Valid Ledoit-Wolf covariance call in `backtesting/engine.py`, solver failure propagation to `RebalanceEvent` / `warnings`.
- **Files:** `backend/app/backtesting/engine.py`, `backend/app/quant/covariance.py`, `backend/tests/test_backtesting_engine.py`.
- **DB/API/UI Implications:** None (backward-compatible API response; populates `warnings` accurately).
- **Tests Required:** Walk-forward test asserting weights $\neq 1/N$ on asymmetric returns; failure propagation test.
- **Acceptance Criteria:** Walk-forward optimization produces genuine optimized weights; solver errors never silently return `1/N`.

### Stage 1 — Core Product Workflows & Persistent Portfolios
- **Objective:** Enable users to save, retrieve, edit, version, and delete portfolios in PostgreSQL and reuse them across all research pages.
- **Existing:** `PortfolioSetupPage.tsx`, `POST /portfolios/validate`, `OverviewPage.tsx`.
- **Missing:** `portfolios` & `portfolio_allocations` tables, `/api/v1/portfolios` CRUD, `PortfolioContext`, `OverviewPage` saved portfolio cards, `Sidebar.tsx` footer version update (`v1.0.0`).
- **Files:** `backend/app/db/models.py`, `backend/alembic/versions/*`, `backend/app/api/v1/portfolio_routes.py`, `backend/app/ops/staging_preflight.py`, `.github/workflows/ci.yml`, `frontend/src/components/pages/PortfolioSetupPage.tsx`.
- **DB Implications:** New Alembic migration; **must update `expected_head` in `staging_preflight.py` and `.github/workflows/ci.yml`**.
- **Security Implications:** Server-side `user_id == current_user.id` ownership checks on all portfolio endpoints.
- **Acceptance Criteria:** Portfolios persist across browser refresh; cross-user GET/PUT/DELETE returns HTTP 403/404.

### Stage 2 — Market-Data Reliability & Provider Abstraction
- **Objective:** Add licensed external data provider adapter(s), retrieval provenance, FX conversion, and survivorship-bias warnings.
- **Existing:** `MarketDataProviderAdapter`, `CSVUploadAdapter`, `quality.py`, `calendars.py`, `dataset_snapshots`.
- **Missing:** Live EOD equity/macro provider adapter (e.g., Tiingo/EODHD/FRED), caching/rate-limit handling, survivorship flags.
- **Files:** `backend/app/market_data/adapters.py`, `backend/app/market_data/service.py`, `backend/app/db/models.py`.
- **Acceptance Criteria:** Provider datasets record `provider_id`, `retrieved_at`, `adjustment_policy`, and pass all 7 `quality.py` checks.

### Stage 3B — Quantitative Reference Validation & Stability Suite
- **Objective:** Independently validate all 21 `backend/app/quant/` modules against closed-form analytical solutions and edge cases ($T < N$, zero variance, NaN/Inf).
- **Files:** `backend/tests/test_quant_reference_validation.py`, `backend/app/analytics/overfitting.py` (fix constant-return skew/kurtosis warning).
- **Acceptance Criteria:** Analytical reference tests pass within documented tolerances ($10^{-6}$ to $10^{-8}$) across Markowitz, BL, ERC, VaR/CVaR, Copula, Brinson, Almgren-Chriss.

### Stage 4 — Backtesting Realism & Bias Controls
- **Objective:** Integrate PIT corporate action adjustments into simulation prep, enforce survivorship-bias disclosures, and add high-volatility/liquidity stress tests.
- **Files:** `backend/app/backtesting/data.py`, `backend/app/backtesting/engine.py`.
- **Acceptance Criteria:** Zero look-ahead leakage verified via perturbation tests; PIT corporate actions reflected accurately.

### Stage 5 — Risk, Execution Disclaimers & UI/UX Polish
- **Objective:** Add mandatory simulated-execution disclaimer on `ExecutionPage.tsx`, resolve 54 `oxlint` warnings, add delete confirmation dialogs, and unify UI polish.
- **Files:** `frontend/src/components/pages/ExecutionPage.tsx`, `frontend/src/components/layout/Sidebar.tsx`, affected page components.
- **Acceptance Criteria:** `npm run lint` reports 0 errors and 0 warnings; `ExecutionPage` clearly states non-brokerage simulation scope.

### Stage 6 — Experiment, Optimization & Report Persistence
- **Objective:** Persist standalone optimization runs (`optimization_runs`) and immutable generated report records (`institutional_reports`) linked to `snapshot_id`.
- **Files:** `backend/app/db/models.py`, `backend/app/api/v1/reporting_routes.py`, `frontend/src/components/pages/ReportsPage.tsx`.
- **Acceptance Criteria:** Saved optimizations and generated PDF dossiers can be reopened, verified via `payload_sha256`, and re-downloaded.

### Stage 7 — Security Hardening, Audit Logging & Backup/Restore
- **Objective:** Add `audit_logs` table, JWT `jti` revocation on logout, disable `Base.metadata.create_all()` in prod, configure cgroup limits, and implement automated `pg_dump` + restore verification script.
- **Files:** `backend/app/auth/security.py`, `backend/app/main.py`, `docker-compose.prod.yml`, `scripts/backup_restore_drill.sh`.
- **Acceptance Criteria:** Logged-out JWT returns 401; automated restore drill passes against fresh PostgreSQL 16 instance.

### Stage 8 — Controlled Staging Provisioning & Acceptance *(Gated on Owner Approval)*
- **Objective:** Provision owner-approved staging host with TLS 443 reverse proxy, run `staging_preflight.py --staging-url https://...`, execute E2E Playwright tests and restore drill.
- **Acceptance Criteria:** `staging_preflight.py` returns `READY FOR STAGING DEPLOYMENT REVIEW` (0 FAIL, 0 BLOCKED).

### Stage 9 — Production Release Readiness *(Gated on Owner Approval)*
- **Objective:** Finalize monitoring/alerting, rollback drill, known-limitations disclosure, and owner release sign-off.
- **Acceptance Criteria:** All P0/P1 release gates in `QPE_RELEASE_READINESS_CHECKLIST.md` signed off.
