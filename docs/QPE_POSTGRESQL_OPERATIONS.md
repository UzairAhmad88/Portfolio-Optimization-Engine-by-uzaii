# QPE PostgreSQL Operations

**Document ID:** QPE-PG-019  
**Phase:** Phase 7 — Operational Readiness & Staging Preparation  
**Date:** 2026-12-06

---

## 1. Compatibility Summary
- **Driver:** `psycopg` v3 (`postgresql+psycopg://` normalized in `backend/app/db/session.py`).
- **Schema:** 16 relational tables across 12 linear Alembic revisions (`head = a7b8c9d0e1f2`).
- **Types:** Fixed-precision `Numeric(12, 8)` / `Numeric(14, 8)` / `Numeric(10, 6)`, `DateTime(timezone=True)`, `BigInteger().with_variant(Integer, "sqlite")`.
- **Production Schema Governance:** `APP_ENV=production` skips `Base.metadata.create_all()` (`init_db()`). All schema changes must run via `alembic upgrade head`.

## 2. Verification Status
- **Configured in GitHub Actions:** `.github/workflows/ci.yml` defines `postgres-integration` (`postgres:16-alpine`, `alembic upgrade head`, `pytest tests/test_postgres_integration.py -v`) and `docker-compose-verification` (`alembic_version == a7b8c9d0e1f2`, container restart persistence). `test_postgres_integration.py` verifies all 19 core/Phase 2/Phase 6 tables.
- **GitHub Actions Execution Evidence:** `gh` CLI is unavailable on this local host, so live GitHub Actions run status could not be inspected from CLI.
- **Local Windows Host Status:** **Not Tested** (`test_postgres_integration.py` skipped because Docker/PostgreSQL is not running locally). Live PostgreSQL verification remains **Pending** until CI or staging execution evidence is observed.
