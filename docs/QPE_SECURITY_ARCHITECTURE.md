# QPE Security Architecture

**Document ID:** QPE-SEC-017  
**Phase:** Phase 6 — Persistent Research Records, Report Management & Security Hardening  
**Date:** 2026-12-06

---

## 1. Authentication & Password Hashing
- Passwords hashed with `bcrypt` (12 rounds) and verified in constant time (`backend/app/auth/security.py`).
- HS256 JWTs signed with `JWT_SECRET_KEY` (production mode fails closed if missing, insecure, or $< 32$ chars).
- Inactive accounts (`is_active=False`) are rejected with HTTP `403` on all protected endpoints (`get_current_active_user`).

## 2. JWT `jti` Revocation
- `create_access_token()` embeds a unique `jti` (`uuid4`) alongside `sub`, `iss`, `iat`, and `exp`.
- `get_current_user()` checks `revoked_tokens` by `jti` and rejects revoked tokens with HTTP `401`.
- `POST /api/v1/auth/logout` extracts the active bearer/cookie token, records its `jti` and `expires_at` in `revoked_tokens`, purges expired denylist entries, logs `auth.token_revoked`, and clears the `access_token` cookie.
- Refresh tokens are **not** introduced in this phase.

## 3. Ownership & Authorization Isolation
- Server-side ownership checks (`user_id == current_user.id` or `role == "admin"`) are enforced on `datasets`, `portfolios`, `backtest_runs`, `optimization_runs`, `institutional_reports`, and `audit_logs`.
- Cross-user lookups/downloads/deletes on `optimization_runs` and `institutional_reports` return HTTP `404` to prevent resource-existence leakage.
