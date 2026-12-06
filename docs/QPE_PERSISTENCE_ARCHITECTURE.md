# QPE Persistence Architecture

**Document ID:** QPE-PER-016  
**Phase:** Phase 6 — Persistent Research Records, Report Management & Security Hardening  
**Date:** 2026-12-06  
**Alembic Head:** `a7b8c9d0e1f2`

---

## 1. Durable Research & Persistence Tables
- **`portfolios` & `portfolio_allocations`** (Rev `f6a7b8c9d0e1`): User-owned portfolio definitions with `Numeric(12, 8)` weights.
- **`optimization_runs`** (Rev `a7b8c9d0e1f2`): Persists optimization inputs (`requested_config_json`, `effective_config_json`, `constraints_json`), `dataset_id`, `dataset_hash`, `Numeric(14, 8)` metrics, `weights_json`, `solver_status`, `solver_warnings_json`, `status` (`completed` vs `failed` — failed optimizations are never stored as `completed`), and `reproducibility_json`.
- **`institutional_reports`** (Rev `a7b8c9d0e1f2`): Persists report metadata (`backtest_id`, `experiment_id`, `report_type`, `report_title`, `status`, `report_version`, `dataset_hash`, `artifact_key`, `artifact_sha256`, `artifact_size_bytes`, `error_message`).
- **`revoked_tokens`** (Rev `a7b8c9d0e1f2`): Persistent JWT `jti` denylist with `expires_at` and opportunistic cleanup.
- **`audit_logs`** (Rev `a7b8c9d0e1f2`): Append-only application-level security audit trail.

## 2. Artifact Storage (`backend/app/reports/storage.py`)
- **Abstraction:** `ArtifactStorageBackend` with `LocalArtifactStorageBackend` storing PDFs under `backend/data/report_artifacts/<uuid>.pdf`.
- **Security Controls:** Strict UUID filename regex (`^[0-9a-fA-F\-]{36}\.pdf$`) preventing path traversal, `%PDF` header validation, SHA-256 verification on write and read, deletion cleanup, and zero raw filesystem paths in API responses.
- **Local vs Production:** Local filesystem storage is **not production-ready** for multi-worker or ephemeral containers; production deployments must implement an object-storage `ArtifactStorageBackend` (e.g. S3/Azure Blob) with encrypted backups.

## 3. Retention, Backup & Recovery Considerations
- Deleting an `institutional_reports` row deletes its local PDF artifact.
- `audit_logs` has no `ON DELETE CASCADE` on `user_id` so audit history survives user deletion.
- Automated backup and restore drills are **NOT IMPLEMENTED** in local dev and remain required before production launch.
- **Stateless vs Persistent Optimization:** `/api/v1/portfolios/optimize` is intentionally retained as a stateless optimization endpoint for interactive/legacy callers; `/api/v1/optimization-runs` provides durable user-owned optimization persistence.
- **Production Schema Governance:** `main.py` skips `init_db()` (`Base.metadata.create_all()`) when `APP_ENV=production|prod`, requiring all production schema changes to run through Alembic (`a7b8c9d0e1f2`).
