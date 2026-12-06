# QPE Risk Register & Problem-Solving Plan

**Document ID:** QPE-RISK-006  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. Prioritized Risk Register

| Risk ID | Severity | Area | Problem | Root Cause | Prob / Impact | Detection | Proposed Solution | Verification | Residual Risk |
|---|---|---|---|---|---|---|---|---|---|
| **RISK-01** | **P0** | Quant / Backtesting | Walk-forward optimization silently returns Equal-Weight (`1/N`) on every run | `backtesting/engine.py:102` calls `covariance_matrix(..., method="ledoit_wolf")` which does not exist, raising `TypeError` caught by bare `except Exception: pass` (line 138) | High / Critical | Unit test asserting walk-forward weights $\neq 1/N$ on asymmetric assets | Implement Ledoit-Wolf shrinkage helper or valid call, remove silent `except Exception: pass`, surface solver errors/warnings | Add deterministic test comparing walk-forward vs equal-weight equity curves | Low |
| **RISK-02** | **P0** | Database / Product | Portfolios cannot be saved, edited, or retrieved across sessions | No `portfolios` or `portfolio_allocations` DB tables; `PortfolioSetupPage` uses ephemeral React state | High / High | Inspect `models.py`; refresh browser after creating portfolio | Design & migrate `portfolios` + `portfolio_allocations` tables, `/api/v1/portfolios` CRUD, and UI integration | Integration tests + multi-user isolation tests (403 on cross-user access) | Low |
| **RISK-03** | **P1** | Market Data | Single CSV-only ingestion; no live/licensed market-data provider or survivorship flags | Only `CSVUploadAdapter` implemented in `adapters.py` | High / High | Inspect `adapters.py`; attempt automated ticker refresh | Build provider adapter (e.g. Tiingo/EODHD/FRED), cache in `price_bars`, record provenance & survivorship warnings | Adapter contract tests + provenance snapshot tests | Medium (vendor outages/licensing) |
| **RISK-04** | **P1** | Operations / DB | No automated PostgreSQL backup daemon or verified restore drill | Manual `pg_dump` documented in runbook only (`staging_preflight.py` `E3` WARNING) | Med / Critical | `staging_preflight.py --env staging` | Deploy scheduled encrypted `pg_dump` + off-host replication + monthly automated restore test | Execute restore drill on staging DB and verify `alembic_version` + row counts | Low |
| **RISK-05** | **P1** | Operations / Security | No provisioned staging host or edge TLS 443 reverse proxy | Localhost only; `D3_LIVE_EXTERNAL_TLS_VERIFIED` is `BLOCKED` | High / High | `staging_preflight.py` | Owner-approved staging provisioning with Caddy/Cloudflare/ALB TLS 443 + HSTS + `X-Forwarded-Proto` | Run `staging_preflight.py --staging-url https://...` -> `READY` | Low |
| **RISK-06** | **P1** | Security / Auth | Unrevokable JWTs (60-min window) & in-memory `LoginRateLimiter` | `security.py` has no token blocklist on logout; rate limiter is process-local | Med / Med | Inspect `security.py` & `auth_routes.py` | Add `jti` token revocation store & persistent `audit_logs` table; move rate limiter to Redis if horizontally scaled | Auth revocation test (401 after logout) + audit log verification | Low |
| **RISK-07** | **P1** | Product / Compliance | `ExecutionPage.tsx` lacks simulated-execution / non-brokerage disclaimer | UI presents Almgren-Chriss & Rebalance Impact without research-only banner | Med / High | `Select-String` on `ExecutionPage.tsx` returned 0 disclaimer matches | Add prominent institutional banner distinguishing simulated execution modeling from live brokerage routing | UI render test asserting disclaimer visibility | Low |
| **RISK-08** | **P1** | Persistence / Reporting | Advanced model runs & PDF reports are not persisted/archived as immutable records | `reporting_routes.py` compiles reports dynamically; 11 quant pages lack run persistence | Med / Med | Refresh `ReportsPage` or `OptimizationPage` | Add `optimization_runs` & `institutional_reports` tables with `payload_sha256` and `snapshot_id` linkage | API + UI persistence tests | Low |
| **RISK-09** | **P2** | Performance / Ops | Heavy synchronous workloads (Monte Carlo, Vine Copula, Chromium PDF) lack container cgroup limits | `docker-compose.yml` lacks `mem_limit`/`cpus` (`E5` WARNING); large simulations run in request threadpool | Med / Med | Inspect `docker-compose.yml`; load test 10k paths + concurrent PDF | Add `deploy.resources.limits` in prod Compose overlay; add async job pattern for long simulations | Load test with concurrent PDF + Monte Carlo requests | Medium |
| **RISK-10** | **P2** | Maintainability / UI | Stale `Sidebar.tsx` footer (`v0.5.0` / `Session 09 UI`), 54 `oxlint` warnings, `init_db()` dual schema init | Legacy UI strings not updated; `main.py` calls `init_db()` on startup | Low / Med | Inspect `Sidebar.tsx:212-216`, `npm run lint`, `main.py:23` | Update Sidebar to `v1.0.0`, fix `oxlint` warnings, disable `create_all()` when `APP_ENV=production` | `oxlint` 0 errors/0 warnings; prod startup uses Alembic only | Low |

---

## 2. Deep-Dive Remediation Playbook for P0 Risks

### RISK-01: Silent Walk-Forward Optimization Fallback (`backtesting/engine.py`)
1. **Real-world impact:** A researcher running a Walk-Forward Max-Sharpe or Min-Variance backtest believes they are evaluating dynamic optimization, when in reality every rebalance silently executes `1/N` equal weights. All downstream Sharpe ratios, tear sheets, and PDF reports are mathematically wrong.
2. **Why current system fails:** `covariance_matrix()` has no `method` kwarg; `except Exception: pass` masks the `TypeError`.
3. **Detection:** Compare `_solve_walk_forward_weights` output against `1/N` on a 3-asset dataset with distinct volatilities/returns; add `warnings` logging when a solver fails.
4. **Prevention:** Implement Ledoit-Wolf shrinkage (or call `robust_optimization` shrinkage), remove bare `except Exception: pass`, and propagate solver status/warnings to `RebalanceEvent` and `BacktestResponse.warnings`.
5. **Recovery:** Flag any historical `backtest_runs` with `strategy_type == "walk_forward_optimization"` created prior to the fix as `needs_recomputation` in release notes.
6. **Test:** Unit test asserting non-equal weights, non-empty solver diagnostics, and explicit failure when data is degenerate instead of silent `1/N`.

### RISK-02: Missing Portfolio Persistence
1. **Real-world impact:** Users lose their portfolio definitions and constraints on every page reload and cannot reference saved portfolios across Optimization, Backtesting, and Reporting.
2. **Why current system fails:** No `portfolios` table or `/api/v1/portfolios` API exists.
3. **Detection:** Attempt to reload browser after creating a portfolio in `PortfolioSetupPage`.
4. **Prevention:** Add `portfolios` & `portfolio_allocations` tables via Alembic migration, server-side ownership checks (`user_id`), and `PortfolioContext` in React.
5. **Recovery:** Additive migration (zero impact on existing 12 tables).
6. **Test:** CRUD API tests, Alembic upgrade/downgrade test, and cross-user 403 isolation test.
