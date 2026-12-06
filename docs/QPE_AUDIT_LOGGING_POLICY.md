# QPE Audit Logging Policy

**Document ID:** QPE-AUD-018  
**Phase:** Phase 6 — Persistent Research Records, Report Management & Security Hardening  
**Date:** 2026-12-06

---

## 1. Controlled Event Taxonomy (`backend/app/security/audit.py`)
- `auth.login`, `auth.logout`, `auth.register`, `auth.token_revoked`, `auth.access_denied` (emitted on cross-user dataset, optimization-run, and report access)
- `portfolio.ownership_violation` (emitted on cross-user portfolio lookup/mutation)
- `optimization_run.created`, `optimization_run.failed`, `optimization_run.deleted`
- `report.generated`, `report.generation_failed`, `report.downloaded`, `report.deleted`
- `account.updated`

## 2. Secret Sanitization & Access Controls
- `sanitize_audit_metadata()` redacts any key containing `password`, `hashed_password`, `token`, `access_token`, `refresh_token`, `jwt`, `secret`, `api_key`, `authorization`, or `cookie` with `"[REDACTED]"`.
- Raw JWTs and plaintext passwords are never logged.
- `GET /api/v1/audit-logs` restricts non-admin users to their own `user_id` records. No update or delete endpoints exist for `audit_logs`.

## 3. Known Limitations
- Audit logging is append-only at the **application layer**; database-level WORM triggers or cryptographic hash-chaining are **not implemented** in local SQLite/dev deployments.
