# QPE Backup & Restore Runbook

**Document ID:** QPE-BRR-020  
**Phase:** Phase 7 — Operational Readiness & Staging Preparation  
**Date:** 2026-12-06

---

## 1. Scope of Backups
- **PostgreSQL Database (`pg_dump -Fc`):** Covers users, datasets, price bars, corporate actions, snapshots, portfolios, allocations, optimization runs, backtest runs, report metadata, revoked tokens, and audit logs.
- **Report PDF Artifacts (`backend/data/report_artifacts/` or future object bucket):** **Not** stored in PostgreSQL. Database backups and artifact storage backups **must** be synchronized together; a DB-only backup cannot recover PDF binaries.

## 2. Procedures (`backend/scripts/pg_backup_restore.sh`)
- **Platform Requirement:** Linux/macOS Bash (`#!/usr/bin/env bash`) with `pg_dump`, `pg_restore`, and `sha256sum` installed. **Not Windows-native** (requires WSL/Linux container).
- Configure connection via environment variables (`PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGPASSWORD`). Never place credentials in scripts or logs.
- **Backup:** `./backend/scripts/pg_backup_restore.sh backup qpe_backup.dump`
- **Verify:** `./backend/scripts/pg_backup_restore.sh verify qpe_backup.dump`
- **Disposable Restore:** `./backend/scripts/pg_backup_restore.sh restore-disposable qpe_backup.dump --confirm-disposable-restore` (refuses execution if `APP_ENV=production` or `ENVIRONMENT=production`).
- **Post-Restore Checks:** Run `alembic current` (expect `a7b8c9d0e1f2`) and verify row counts on `users`, `datasets`, `portfolios`, `backtest_runs`, `optimization_runs`, and `institutional_reports`.

## 3. Drill & Guardrail Test Status
- **Argument & Safety Guards:** Static & Bash-guard checks added in `test_backup_restore_script_safety_guards`.
- **Live Backup/Restore Drill:** **Not Executed / Blocked** pending staging PostgreSQL provisioning.
