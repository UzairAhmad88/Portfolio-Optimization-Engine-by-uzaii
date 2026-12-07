# QPE — Phase 8.2.2A Acceptance Criteria

**Revision:** `b8c9d0e1f2a3` (from `a7b8c9d0e1f2`)  
**Scope:** Database schema, additive Alembic migration, SQLite/PostgreSQL compatibility, and ORM integrity (`Phase 8.2.2A`).

---

## 1. Schema & Migration Criteria
1. **Single Clean Head:** `alembic heads` reports only `b8c9d0e1f2a3 (head)` revising `a7b8c9d0e1f2`, with zero changes to historical migration files.
2. **Legacy Record Preservation:** Pre-existing rows in `research_experiments`, `research_experiment_runs`, and `optimization_runs` survive `a7b8c9d0e1f2 -> b8c9d0e1f2a3` intact (`research_experiments` batch rebuild does not cascade-delete `research_experiment_runs`), receive `workspace_type == "backtesting"`, and retain `NULL` for all new nullable columns.
3. **Explicit Naming:** Every new FK (`fk_*`), index (`ix_*`), and check constraint (`ck_research_experiment_runs_result_payload_exclusivity`) is explicitly named and verified via SQLAlchemy `inspect()`.
4. **Exclusivity Constraint:** `ck_research_experiment_runs_result_payload_exclusivity` rejects rows with both a typed domain FK and non-NULL `result_payload_json`, while permitting multi-FK combinations (`backtest_id` + `performance_report_id` with `result_payload_json IS NULL`) and ephemeral payload rows (all 5 typed FKs `NULL`).
5. **Referential Integrity & `ON DELETE SET NULL`:** Invalid FK values fail with `IntegrityError` (with SQLite `PRAGMA foreign_keys=ON` and on PostgreSQL 16); deleting a referenced `DatasetSnapshotModel`, `OptimizationRunModel`, or `ScenarioRunModel` sets the referencing FK to `NULL` while preserving `reproducibility_json` provenance.
6. **Round-Trip Downgrade:** `alembic downgrade a7b8c9d0e1f2` followed by `alembic upgrade head` completes cleanly on isolated SQLite and PostgreSQL 16 test databases.

---

## 2. Verification Evidence (Phase 8.2.2A)
- **Focused SQLite migration & ORM tests:** `backend/tests/test_phase8_2_2_migration_and_models.py` (`4 passed`).
- **Full SQLite backend suite:** `pytest --ignore=tests/test_postgres_integration.py -q` on isolated fresh SQLite DB (`802 passed, 1 skipped, 14 warnings`).
- **PostgreSQL 16 integration suite:** `backend/tests/test_postgres_integration.py` (`test_postgres_fresh_migration_to_head` updated to `b8c9d0e1f2a3`, plus `test_postgres_phase8_2_2_schema_constraints_and_roundtrip` — `4 skipped` locally when `POSTGRES_TEST_URL` is unset; executes in GitHub Actions `postgres-integration` job).

---

## 3. Out-of-Scope Work (Deferred)
- **Phase 8.2.2B:** Snapshot replay enforcement (`resolve_snapshot_price_panel()`) across `optimization_run_service`, `risk_simulation/service`, `scenarios/service`, and `performance/service`.
- **Phase 8.2.3:** Unified `ResearchService` workspace execution, `result_payload_json` persistence, and `POST /research/runs/{run_id}/reproduce`.
