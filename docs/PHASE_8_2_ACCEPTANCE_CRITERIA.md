# QPE — Phase 8.2 Acceptance Criteria

**Baseline:** `main` @ `a45cd23f18ed92f471062f4153ab2e8e4a844035`

---

## 1. First Implementation Unit (Session 8.2.1) Acceptance Criteria *(Met Locally)*
1. **Auth-Gated `DatasetContext`:** Verified in `phase8-workflow-foundation.test.tsx` (unauthenticated mount makes `0` `/datasets` calls; login loads datasets; user switch & logout clear stale state; retry recovers from error).
2. **`OptimizationPage` Persistence & Reload:** Verified in `phase8-workflow-foundation.test.tsx` (`portfolio_id` passed to `createOptimizationRun`; `"Load"` restores `optimization_result` without calling solver; `deleteOptimizationRun` failure displays `runsError`).
3. **Error Surfacing & Native Dialog Removal:** Verified in `ReportsPage.tsx`, `PerformancePage.tsx`, `ResearchLabPage.tsx`, and `phase8-workflow-foundation.test.tsx` (`ConfirmDialog` `role="dialog"` replaces `confirm()`/`alert()`; archive/download errors surface cleanly).
4. **`SnapshotSelector` Component:** Verified in `phase8-workflow-foundation.test.tsx` (loading, empty validation, error/retry, `createDatasetSnapshot`, and `manifest_sha256`/metadata display).
5. **Verification:** `phase8-workflow-foundation.test.tsx` (`8` passed), `npm run lint` (`0` errors, `59` warnings), `npm test` (`9` files / `110` passed), `npm run build` (`built in 847ms`), `git diff --check` (`0`). *(Note: Responsive layout at 390px/768px/1440px was verified by CSS flex/grid/max-width inspection; live browser viewport testing awaits Playwright in P3.)*

---

## 2. Full Phase 8.2 Completion Acceptance Criteria
1. **Universal Snapshot Binding & Fail-Closed Replay:**
   - Every persisted run (`OptimizationRunModel`, `BacktestRunModel`, `RiskSimulationRunModel`, `ScenarioRunModel`, `PerformanceReportModel`, `ResearchExperimentRunModel`) accepts and stores `snapshot_id`.
   - Mutating underlying `PriceBarModel` rows after snapshot creation does not alter replay outputs; tampering `frozen_payload_json` or deleting the snapshot fails closed (`SnapshotIntegrityError` / `404`/`409`) without falling back to mutable tables.
2. **Zero Ephemeral-Only Core Research Workspaces:**
   - All 12 previously ephemeral workspaces (`EfficientFrontier`, `PortfolioComparison`, `RiskAnalytics`, `BlackLitterman`, `RiskParity`, `RobustOptimization`, `FactorInvesting`, `MultiAsset`, `Execution`, `RegimeSwitching`, `BrinsonAttribution`, `CopulaTailRisk`) can execute and persist runs to `ResearchExperimentRunModel` and reload saved results across browser refreshes.
3. **Deterministic Reproduction:**
   - `POST /api/v1/research/runs/{run_id}/reproduce` produces bit-identical results (including stochastic runs via stored `random_seed`) when re-executed against the original `snapshot_id` and `config_json`.
4. **Cross-Tenant Ownership Isolation:**
   - Every experiment/run/comparison/reproduction endpoint derives `user_id` strictly from `get_current_active_user` and rejects cross-user access (`403`/`404`) for non-admin accounts.
5. **Database Migration & CI Parity:**
   - Alembic migration upgrades cleanly from `a7b8c9d0e1f2` and downgrades cleanly on both SQLite and PostgreSQL 16 (`test_postgres_integration.py`).
   - All 4 GitHub Actions jobs (`backend-tests`, `postgres-integration`, `frontend-build-and-test`, `docker-compose-verification`) pass.
