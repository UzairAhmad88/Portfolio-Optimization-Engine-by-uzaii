# QPE Production Configuration Checklist

**Document ID:** QPE-PCC-022  
**Phase:** Phase 7 — Operational Readiness & Staging Preparation  
**Date:** 2026-12-06

---

| Control | Requirement | Implementation / Verification | Status |
|---|---|---|---|
| `APP_ENV=production` | Required in staging/prod | `is_production_environment()` | **Implemented** |
| `JWT_SECRET_KEY` | Mandatory, $\ge 32$ chars, not in blacklist | `get_jwt_secret_key()` fails closed at startup | **Implemented & Tested Locally** |
| `DATABASE_URL` | Mandatory PostgreSQL URL; SQLite rejected | `validate_database_configuration()` fails closed | **Implemented & Tested Locally** |
| `init_db()` Guard | Skipped in production; Alembic only | `main.py` `lifespan()` skips `init_db()` | **Implemented & Tested Locally** |
| `COOKIE_SECURE` | `Secure` cookie flag enforced in production | `auth_routes.py` defaults `Secure=True` in prod | **Implemented & Tested Locally** |
| `CORS_ORIGINS` | Explicit origins only; `*` rejected | `main.py` strips `*` | **Implemented** |
| `/api/v1/health` | Minimal status (`status`, `stage`, `database`), zero secrets | `routes.py` | **Implemented & Tested Locally** |
| Reverse Proxy / TLS 443 | Upstream HTTPS termination + `X-Forwarded-Proto` | Infra prerequisite | **Blocked pending Owner Approval** |
