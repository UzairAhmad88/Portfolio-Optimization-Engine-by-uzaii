# QPE — Phase 8.0 Implementation Roadmap

**Baseline:** `main` @ `eb17e0dbb11e3d595a9fa8bf63d7c07c0e9490a7` (Alembic `a7b8c9d0e1f2`)
**Recommended First Phase:** **Phase 8.1 — P0 Security, Data Integrity & Quant Correctness Remediation**

---

## 1. Recommended Implementation Sequence

### Phase 8.1 — P0 Security, Data Integrity & Quant Correctness *(Completed Locally — Pending Commit/Push)*
**Goal:** Eliminate all 6 identified P0 defects with zero schema risk and full regression coverage.
1. **Lock down registration role (`backend/app/auth/schemas.py`, `auth/service.py`):** Completed.
2. **Fail-closed JWT revocation (`backend/app/auth/dependencies.py`):** Completed (`503` fail-closed).
3. **Fix CSV `adjusted_close` mapping (`backend/app/market_data/service.py`, `repository.py`):** Completed.
4. **Decouple in-memory LRU eviction from DB deletion (`backend/app/market_data/service.py`):** Completed.
5. **Fix `ELLIPSOIDAL` Robust Optimization (`backend/app/quant/robust_optimization.py`):** Completed (including Phase 8.1.2 gross-exposure enforcement, `NON_POSITIVE_EXCESS_RETURNS` guard, and `worst_case_return_vector` consistency).
6. **Fix missing `Content-Type: application/json` headers (`frontend/src/api/client.ts`):** Completed centrally in `secureFetch`.

**Verification Results:**
- `git diff --check`: exited `0`.
- Backend `pytest -q`: **798 passed, 4 skipped** (3 PostgreSQL integration tests + 1 Windows bash test), 14 warnings (`358.43s`).
- Frontend `npm run lint`: **0 errors, 55 warnings** (Phase 8.1; unchanged in Phase 8.1.2).
- Frontend `npm test`: **8 passed** files, **102 passed** tests (Phase 8.1; unchanged in Phase 8.1.2).
- Frontend `npm run build`: succeeded (Phase 8.1; unchanged in Phase 8.1.2).
- **Next Recommended Phase:** **Phase 8.2 — P1 Workflow Persistence, Snapshot Binding & Auth UX** (after committing and pushing Phase 8.1 + running CI PostgreSQL/Docker verification).

---

### Phase 8.2 — P1 Workflow Persistence, Snapshot Binding & Auth UX
**Goal:** Make all core research workspaces reproducible, persisted, and error-transparent.
1. **Alembic migration for `snapshot_id` + unified research run persistence:**
   - Add nullable `snapshot_id` FK to `optimization_runs` and `risk_simulation_runs`.
   - Introduce a generic `quant_analysis_runs` (or domain-typed) persistence table for Frontier, Black-Litterman, Risk Parity, Robust, Factor, Copula, Regime, and Attribution runs.
2. **Frontend workflow fixes:**
   - Gate `DatasetContext` initial fetch on `isAuthenticated` and trigger refresh on login.
   - Pass `portfolio_id` and `snapshot_id` from `OptimizationPage.tsx` to `createOptimizationRun`, and add run reload/comparison.
   - Surface archive errors in `ReportsPage.tsx` and replace native `alert()` calls with inline error banners.

**Exit Criteria:** Zero ephemeral-only core research pages; snapshot replay tests pass; `DatasetContext` emits zero 401s on the login screen.

---

### Phase 8.3 — P1 Quantitative Credibility & Live Market-Data Adapter
**Goal:** Address major research credibility limits in backtesting, factors, PIT, and market-data ingestion.
1. **Walk-forward backtester upgrades (`backend/app/backtesting/engine.py`, `costs.py`):**
   - Support custom `InvestmentConstraints`, pluggable allocators (`hrp`, `erc`, `bl`, `robust`), short borrow costs, and optional hard ADV participation clipping with multi-day fill carryover.
2. **External factor ingestion (`backend/app/quant/factor_model.py`, `factor_routes.py`):**
   - Allow uploaded/persisted external factor return series alongside explicit `"synthetic_proxy"` labeling when fallback is used.
3. **Survivorship & PIT hardening (`backend/app/market_data/`, `db/models.py`):**
   - Add optional `delisted_date` on `AssetModel` and `ingestion_timestamp` on `PriceBarModel`; surface prominent PIT warnings when `use_point_in_time=False`.
4. **Wire `fetch_provider_bars()` & live EOD provider adapter:**
   - Expose read-only `POST /market-data/fetch` using `MarketDataCache` + `execute_with_retry()` and at least one configurable external EOD provider adapter (fail-closed when API key is absent).

**Exit Criteria:** Gates C & D pass; adversarial PIT tests pass; live provider adapter verified with mocked HTTP and optional live smoke check.

---

### Phase 8.4 — P2 Research Refinements & P3 Scale/Polish
**Goal:** Deepen statistical rigor and product polish.
1. **P2 Quant Refinements:** Selectable `covariance_method` (`sample`, `ledoit_wolf`, `constant_correlation`, `ewma`, `rmt_denoised`) across MVO/Frontier/BL/RiskParity; rotated Archimedean & R-Vine copulas + GoF; Student-t HMM + multi-start EM + BIC; Kupiec/Christoffersen VaR backtesting; overfitting `N_eff` + Lo (2002) Sharpe variance; `SymbolMappingRegistry` & `align_cross_market_sessions()` wiring + `PSXCalendar` extension past 2026.
2. **P3 Scale & Polish:** Playwright E2E browser suite, clean Vitest `act()` warnings, remove stale `Stage XX`/`Session 10` UI labels, and optional Redis/S3 adapters.

---

## 2. Technical Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| **Alembic migration drift on PostgreSQL vs SQLite** | Medium | High | Use `op.batch_alter_table` for SQLite-safe alterations and verify in CI `postgres-integration` + `docker-compose-verification`. |
| **Breaking existing frontend mocks when fixing `apiClient` headers** | Low | Medium | Update `api-client.test.ts` assertions to verify `Content-Type: application/json` without altering response schemas. |
| **Performance regression in `ELLIPSOIDAL` or R-Vine optimization** | Medium | Medium | Enforce solver iteration/time bounds and benchmark runtime in `backend/tests/test_validation_*.py`. |
| **Live provider rate limits / API key leakage** | Medium | High | Keep external provider keys strictly server-side, never log keys, and gate live tests behind explicit opt-in env vars. |
