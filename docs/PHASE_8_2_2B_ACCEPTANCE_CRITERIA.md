# QPE — Phase 8.2.2B Acceptance Criteria

**Baseline:** `main` @ `f719e5cb20084bd0e10b624df5cb17cf80b21c24` (Alembic `b8c9d0e1f2a3`)

---

## 1. Security & Integrity Criteria
1. **Dataset-Snapshot Binding:** Supplying a `snapshot_id` belonging to a different `dataset_id` fails closed (`422`).
2. **Ownership Enforcement:** Non-owner, non-admin users cannot resolve or attach another user's private snapshot (`403`/`404`), including snapshots whose `user_id` is `None`.
3. **Fail-Closed Replay:** Missing (`404`) or tampered (`409` `SnapshotIntegrityError`) snapshots fail closed across optimization, risk simulation, scenario, and performance services with **zero** fallback to `PriceBarModel` / `get_dataset_rows()`.
4. **Post-Snapshot Immutability:** Mutating or deleting underlying `PriceBarModel` rows after snapshot creation does not change outputs for snapshot-bound optimization, risk simulation, scenario, or performance runs.
5. **Backtest-Performance Consistency:** Performance evaluations linked to a `backtest_id` inherit `backtest.snapshot_id`, reject mismatched `dataset_id` or `snapshot_id` (`422`), and use snapshot data for benchmark & constituent extraction.

## 2. Backward Compatibility & Provenance Criteria
1. **Legacy Requests:** Requests omitting `snapshot_id` continue to execute cleanly with `snapshot_id=None`, preserving existing API behavior.
2. **Provenance Preservation:** Snapshot-bound runs persist `snapshot_id` on their domain run model and record `{snapshot_id, manifest_sha256}` in `reproducibility_json` (for optimization and research runs) so historical provenance survives snapshot deletion (`ON DELETE SET NULL`).
3. **Mathematical Equivalence:** With identical bar data, snapshot-bound runs produce identical quantitative metrics to operational-table runs.

## 3. Verification Gates
- Dedicated tests covering snapshot binding, post-snapshot bar mutation immunity, tampered/missing snapshot rejection, cross-dataset mismatch, cross-tenant isolation, and backtest-to-performance snapshot inheritance.
- Full SQLite backend suite (`pytest --ignore=tests/test_postgres_integration.py`) passes with zero regressions.
- Full GitHub Actions CI (`backend-tests`, `postgres-integration`, `frontend-build-and-test`, `docker-compose-verification`) passes.
