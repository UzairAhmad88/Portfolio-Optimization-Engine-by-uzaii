# QPE Staging Readiness Plan

**Document ID:** QPE-SRP-023  
**Phase:** Phase 7 — Operational Readiness & Staging Preparation  
**Date:** 2026-12-06

---

## 1. Readiness Classification
- **Application & Local Persistence/Security Engineering:** **Locally Tested** (`786+` backend tests, `101` frontend tests).
- **CI PostgreSQL & Docker Compose Verification:** **Configured in `.github/workflows/ci.yml`** (`postgres-integration`, `docker-compose-verification`); **Not Verified via Live CI Run** on this host (`gh` CLI unavailable).
- **External Staging Prerequisites (Blocked Pending Owner Approval):**
  1. Hosting provider, region, domain, and budget approval.
  2. Live PostgreSQL 16 instance + `alembic upgrade head` (`a7b8c9d0e1f2`) + live `test_postgres_integration.py` execution.
  3. Live backup/restore drill using `pg_backup_restore.sh`.
  4. Upstream TLS 443 reverse proxy + `staging_preflight --env staging --staging-url https://<domain> --live-db-verified`.
  5. Shared object storage backend for multi-worker PDF artifacts (if scaling beyond 1 worker).
