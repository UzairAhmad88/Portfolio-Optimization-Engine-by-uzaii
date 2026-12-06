# QPE Current State Audit

**Document ID:** QPE-AUDIT-001  
**Audit Date:** 2026-12-05  
**Repository:** `UzairAhmad88/Portfolio-Optimization-Engine-by-uzaii`  
**Local Path:** `d:\Quants\Projects\quant-portfolio-engine-starter`  
**Branch / HEAD:** `main` @ `110ef8ec80ef549de09de8fb8cb9ddbae73e407c` (`110ef8e`)  
**Reported Application Version:** `1.0.0` (`backend/pyproject.toml`, `backend/app/main.py`, `frontend/package.json`)  

---

## 1. Repository & Baseline Verification

| Attribute | Verified Value | Source |
|---|---|---|
| Git Branch | `main` (tracking `origin/main`) | `git status --short --branch` |
| Git HEAD | `110ef8ec80ef549de09de8fb8cb9ddbae73e407c` | `git rev-parse HEAD` |
| Working Tree | Clean (note: `quant_portfolio.db` exists at repo root and is gitignored) | `git status` |
| Backend Framework | Python `>=3.11`, FastAPI `>=0.115.0`, Pydantic `>=2.8.0`, SQLAlchemy `>=2.0.0`, Alembic `>=1.13.0` | `backend/pyproject.toml` |
| Frontend Framework | React `19.2.8`, TypeScript `~6.0.2`, Vite `8.3.0`, Lucide React `1.59.0` | `frontend/package.json` |
| Quantitative Libraries | NumPy `>=2.0.0`, SciPy `>=1.13.0`, Pandas `>=2.2.0` (custom pure-Python/NumPy/SciPy modules in `backend/app/quant/`) | `backend/pyproject.toml` |
| Auth Stack | `pyjwt >=2.8.0` (HS256, 60-min default expiry), `bcrypt >=4.0.0` (rounds=12), `LoginRateLimiter` (in-memory) | `backend/app/auth/security.py` |
| PDF Generation | Headless Chromium (`--headless=new --print-to-pdf`) + `pypdf >=6.21.2` | `backend/app/reports/renderer.py` |
| Database | PostgreSQL 16 (`psycopg[binary] >=3.2.0`) in Docker/CI; SQLite fallback (`sqlite:///./quant_portfolio.db`) in dev/test | `backend/app/db/session.py` |
| Alembic Head | `a7b8c9d0e1f2` (12 linear migrations; updated in Phase 6) | `alembic heads`, `alembic history` |

---

## 2. Audit of Previous Implementation Report (Claim Verification)

Per Section 3.4, every significant claim from the prior session report was independently checked against the repository:

| Claim from Previous Report | Classification | Repository Evidence |
|---|---|---|
| "18 navigation views" / "18 views rendered" | **Contradicted by repository evidence** | `Sidebar.tsx` (`NavItem` union) and `App.tsx` (`switch (currentNav)`) actually register **23** views, and `frontend/src/components/pages/` contains **23** `.tsx` page files. |
| "28 route modules registered in `main.py`" | **Contradicted by repository evidence** | `backend/app/api/v1/` contains **17** route files (`routes.py` + 16 included sub-routers), plus `schemas.py` and `__init__.py`. `main.py` mounts only `v1_router` under `/api/v1`. |
| "Password hashing via Argon2id (`argon2-cffi`)" | **Contradicted by repository evidence** | `backend/app/auth/security.py` uses `bcrypt.hashpw` / `bcrypt.checkpw` (12 rounds). `argon2-cffi` is neither in `pyproject.toml` nor imported anywhere in `backend/app/`. |
| "30-minute JWT access token expiration" | **Contradicted by repository evidence** | `backend/app/auth/security.py:22` sets `DEFAULT_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))`. |
| "Scikit-learn, ReportLab 4.2.5" used in backend | **Contradicted by repository evidence** | `Select-String` across `backend/app/**/*.py` for `sklearn`, `reportlab`, `argon2` returned **0 matches**; none are in `pyproject.toml`. |
| "Database stores ... `reports` ... `backtest_equity_points`, `backtest_positions`" | **Contradicted by repository evidence** | `backend/app/db/models.py` defines **10** tables: `users`, `datasets`, `dataset_assets`, `price_bars`, `corporate_actions`, `dataset_snapshots`, `backtest_runs`, `scenario_runs`, `risk_simulation_runs`, `performance_reports`, `research_experiments`, `research_experiment_runs` (**12** tables total — no `reports`, `backtest_equity_points`, or `backtest_positions`; curves/events are stored as JSON text columns on `backtest_runs`). |
| "Portfolios have no dedicated relational `portfolios` table or CRUD endpoints" | **Independently verified** | Confirmed in `backend/app/db/models.py` and `backend/app/api/v1/routes.py` (only `/portfolios/validate`, `/portfolios/optimize`, `/portfolios/efficient-frontier`, `/portfolios/compare` exist). |
| "`ReportsPage.tsx` mounted in `Sidebar.tsx`, `Header.tsx`, `App.tsx`" | **Independently verified** | Verified in commit `110ef8e` and inspected in all three files. |
| "Alembic migration head is `e5f6a7b8c9d0` (10 migrations)" | **Independently verified** | Confirmed via `alembic heads` (`e5f6a7b8c9d0 (head)`) and `alembic history` (10 revisions). |
| "Frontend Vitest 92 passed across 6 files, `tsc -b && vite build` exits 0" | **Independently verified** | Re-executed `npm test` (92/92 passed) and `npm run build` (Exit 0) in this audit. |

---

## 3. Frontend Pages & Routes Inventory (Actual Count: 23 Pages)

All 23 routes are registered in `frontend/src/App.tsx` (`MainApp` `switch (currentNav)`) and `frontend/src/components/layout/Sidebar.tsx`. Authentication is enforced globally in `MainApp` (`if (!isAuthenticated) return <AuthPage />`). Note: `Sidebar.tsx` footer hardcodes stale metadata `v0.5.0` and `Session 09 UI` (`lines 212, 216`).

| # | Nav ID | Component File | Purpose | UI / API / DB Integration | States (Load/Err/Empty) & Tests | Defects / Gaps |
|---|---|---|---|---|---|---|
| 1 | `overview` | `OverviewPage.tsx` | Workspace telemetry & quick navigation | Complete UI; reads `DatasetContext`; no portfolio list | Basic empty/connected states; tested in `App.test.tsx` | No saved-portfolios count or recent runs summary from DB |
| 2 | `market-data` | `MarketDataPage.tsx` | CSV upload, validation, query, quality audit, snapshots | Full UI + `/market-data/*` & `/datasets/*/snapshots` APIs + PostgreSQL/SQLite | Load/Err/Empty present; `snapshot-provenance.test.tsx` | CSV-only ingestion; no external market-data provider connector |
| 3 | `portfolio-setup` | `PortfolioSetupPage.tsx` | Universe & constraint configuration + validation | UI + `POST /portfolios/validate`; **no DB persistence** | Load/Err present; no saved portfolio CRUD | **P0:** Portfolios are ephemeral React state (`activePortfolio`); lost on refresh |
| 4 | `optimization` | `OptimizationPage.tsx` | Min-Var, Max-Sharpe, Equal-Weight SLSQP solver | UI + `POST /portfolios/optimize`; **no DB persistence** | Load/Err present | Optimization runs are not persisted or reloadable |
| 5 | `efficient-frontier` | `EfficientFrontierPage.tsx` | Markowitz frontier curve & GMV anchor | UI + `POST /portfolios/efficient-frontier`; **no DB** | Load/Err present | Results ephemeral; not linked to experiment snapshots |
| 6 | `risk-analytics` | `RiskAnalyticsPage.tsx` | Volatility, Sharpe, Sortino, drawdown tear-sheet | UI + risk calculation APIs; ephemeral | Load/Err present | `oxlint` `set-state-in-effect` / missing `useEffect` deps warning |
| 7 | `comparison` | `PortfolioComparisonPage.tsx` | Side-by-side GMV / Max Sharpe / Equal / Custom | UI + `POST /portfolios/compare`; **no DB** | Load/Err present | Ephemeral; cannot compare saved DB portfolios |
| 8 | `backtesting` | `BacktestingPage.tsx` | Walk-forward & target-weight historical simulation | UI + `/backtests` CRUD + `backtest_runs` DB | Load/Err/Empty present | **P0 Backend Defect:** Walk-forward optimizer silently falls back to `1/N` (see Section 5) |
| 9 | `scenario-analysis` | `ScenarioAnalysisPage.tsx` | Shock, historical window, covariance stress tests | UI + `/scenarios` APIs + `scenario_runs` DB | Load/Err/Empty present | Needs stronger stress-test presets & macro documentation |
| 10 | `monte-carlo` | `MonteCarloPage.tsx` | Multivariate Normal / Student-t path simulation | UI + `/risk-simulations` APIs + `risk_simulation_runs` DB | Load/Err/Empty present | Seed optional; large path/horizon synchronous |
| 11 | `performance` | `PerformancePage.tsx` | Benchmark alpha/beta/IR & Menchero attribution | UI + `/performance` APIs + `performance_reports` DB | Load/Err/Empty present | Relies on benchmark asset inside uploaded dataset |
| 12 | `reports` | `ReportsPage.tsx` | Institutional reports library & PDF preview | UI + `listBacktests` + `/reports/unified/{id}` + PDF download | Load/Err/Empty present; `reports-page.test.tsx` (4 tests) | **P1:** Reports are synthesized on-the-fly from `backtest_runs`, not persisted as immutable report records |
| 13 | `research-lab` | `ResearchLabPage.tsx` | Experiments, runs, CSCV/PBO/DSR overfitting studio | UI + `/research/*` + `research_experiments` & `runs` DB | Load/Err/Empty present; `overfitting-diagnostics.test.tsx` (21 tests) | Complex UI; strong test coverage |
| 14 | `robust-optimization` | `RobustOptimizationPage.tsx` | Box/Ellipsoidal uncertainty & covariance shrinkage | UI + `/robust/*` APIs; **no DB persistence** | Load/Err present | Ephemeral results |
| 15 | `black-litterman` | `BlackLittermanPage.tsx` | Implied equilibrium + Bayesian views + BL backtest | UI + `/black-litterman/*` APIs; **no DB persistence** | Load/Err present | Ephemeral results |
| 16 | `risk-parity` | `RiskParityPage.tsx` | ERC & HRP (López de Prado) | UI + `/risk-parity/*` APIs; **no DB persistence** | Load/Err present | Ephemeral results |
| 17 | `factor-investing` | `FactorInvestingPage.tsx` | Factor decomposition & dynamic factor backtest | UI + `/factors/*` APIs; **no DB persistence** | Load/Err present | Requires factor series / dataset alignment |
| 18 | `multi-asset` | `MultiAssetPage.tsx` | Asset class bounds, cash drag, FX hedging | UI + `/multi-asset/*` APIs; **no DB persistence** | Load/Err present | FX rates/hedging inputs user-supplied |
| 19 | `execution` | `ExecutionPage.tsx` | Almgren-Chriss trajectory & rebalance impact | UI + `/execution/*` APIs; **no DB persistence** | Load/Err present | **P1 Product/Compliance:** Zero disclaimer distinguishing simulated execution from live brokerage |
| 20 | `regime-switching` | `RegimeSwitchingPage.tsx` | Gaussian HMM (2-3 regimes) & vol targeting | UI + `/regime-switching/*` APIs; **no DB persistence** | Load/Err present | Ephemeral results |
| 21 | `brinson-attribution` | `BrinsonAttributionPage.tsx` | Brinson-Fachler & Cariño multi-period linking | UI + `/attribution/*` APIs; **no DB persistence** | Load/Err present | Ephemeral results |
| 22 | `copula-tail-risk` | `CopulaTailRiskPage.tsx` | Clayton/Gumbel/Student-t/Gaussian copulas & TRP | UI + `/copulas/*` APIs; **no DB persistence** | Load/Err present | `oxlint` `immutability` & `exhaustive-deps` warnings; largest single file (137 KB) |
| 23 | `system-info` | `SystemInfoPage.tsx` | Backend `/health` & stage telemetry | UI + `GET /api/v1/health` | Load/Err present | Displays internal stage string (`copula_tail_risk`) |

**Unused / Duplicate Check:** No broken navigation destinations (`NavItem` matches `App.tsx` `switch` 1:1 and `Header.tsx` `pageTitles` 1:1). No placeholder pages found; all 23 pages are substantive React components wired to `apiClient`. However, `oxlint` reports 54 warnings across page components (`set-state-in-effect`, `exhaustive-deps`, `immutability`).

---

## 4. Backend Modules & Database Audit

### 4.1 API Routers (`backend/app/api/v1/`)
17 Python route files mounted under `/api/v1`:
`routes.py` (health, market-data, corporate actions, quality audit, calendars, portfolio validate/optimize/frontier/compare, snapshots), `auth_routes.py`, `backtesting_routes.py`, `scenario_routes.py`, `risk_simulation_routes.py`, `performance_routes.py`, `research_routes.py`, `robust_routes.py`, `black_litterman_routes.py`, `risk_parity_routes.py`, `factor_routes.py`, `multi_asset_routes.py`, `execution_routes.py`, `regime_switching_routes.py`, `attribution_routes.py`, `copula_routes.py`, `reporting_routes.py`.

### 4.2 Database Schema (`backend/app/db/models.py`, 12 Tables)
1. `users` — `id`, `email`, `hashed_password` (bcrypt), `full_name`, `role`, `is_active`, timestamps.
2. `datasets` — `id`, `user_id` (FK `users.id`), `is_shared`, `filename`, `source_type`, `content_sha256`, `point_in_time_status`, `calendar_version`, `adjustment_policy_version`.
3. `dataset_assets` — per-dataset asset summary (`TICKER:MARKET`, currency, date range, count).
4. `price_bars` — daily OHLCV + `adj_close` (`BigInteger` PK, unique `(dataset_id, ticker, market, date)`).
5. `corporate_actions` — splits, reverse splits, dividends, PIT flags (`announcement_date`, `ex_date`, `is_point_in_time_verified`).
6. `dataset_snapshots` — immutable SHA-256 Merkle manifest + `frozen_payload_json`.
7. `backtest_runs` — metadata + `strategy_config_json`, `summary_metrics_json`, `equity_curve_json`, `rebalance_events_json`.
8. `scenario_runs` — stress test config & outputs.
9. `risk_simulation_runs` — Monte Carlo config, VaR/CVaR, distribution bins & trajectories.
10. `performance_reports` — benchmark attribution metrics & timeseries.
11. `research_experiments` — experiment metadata, `config_fingerprint`, `version`.
12. `research_experiment_runs` — links `experiment_id`, `snapshot_id`, `backtest_id`, `performance_report_id`, `risk_simulation_id`.

**Critical Persistence Gap:** There is **no `portfolios` table**, **no `portfolio_allocations` table**, **no `optimization_runs` table**, **no `audit_logs` table**, and **no persisted `institutional_reports` table**.

---

## 5. Critical Bugs & Deficiencies Discovered in Audit

1. **P0 — Silent Walk-Forward Backtest Failure (`backend/app/backtesting/engine.py:102, 138-141`):**
   `_solve_walk_forward_weights()` calls `covariance_matrix(ret_df, method="ledoit_wolf", annualized=True, periods_per_year=periods_per_year)`. However, `covariance_matrix()` in `backend/app/quant/covariance.py:33-39` accepts `(returns, ddof=1, handle_na="drop_any", annualized=False, periods_per_year=252)` and **does NOT accept `method`**. This raises `TypeError` on every call, which is silently swallowed by `except Exception: pass` on lines 138–139, returning `equal_w` (`1/N`) for **every walk-forward optimization backtest**.
2. **P0 — Missing Relational Portfolio Persistence:**
   Users cannot save, list, edit, version, or delete portfolios in PostgreSQL. `PortfolioSetupPage` only sets in-memory `activePortfolio` state.
3. **P1 — No Live Market-Data Providers:**
   `CSVUploadAdapter` is the only implemented adapter in `backend/app/market_data/adapters.py`. All historical data depends on manual user CSV uploads.
4. **P1 — Ephemeral Advanced Model Results & Unpersisted PDF Reports:**
   Optimizations, Efficient Frontier, Robust, Black-Litterman, Risk Parity/HRP, Factor, Multi-Asset, Execution, Regime-Switching, Brinson Attribution, and Copula runs are not persisted. Institutional PDF reports are assembled dynamically and not stored/versioned with immutable artifacts.
5. **P1 — In-Memory Rate Limiter & Unrevokable JWTs:**
   `LoginRateLimiter` is process-local in-memory (`threading.Lock`); JWTs (`ACCESS_TOKEN_EXPIRE_MINUTES=60`) have no token revocation/blocklist on logout.
6. **P1 — Missing Simulated-Execution Disclaimer on `ExecutionPage.tsx`:**
   No UI banner/disclaimer clarifying that Almgren-Chriss / Market Impact outputs are theoretical research simulations, not live brokerage execution.
7. **P2 — Stale UI Branding (`Sidebar.tsx:212-216`) & `oxlint` Warnings:**
   Sidebar displays `v0.5.0` / `Session 09 UI` instead of `v1.0.0`. Frontend has 54 `oxlint` warnings.
8. **P2 — `quant_portfolio.db` in Repo Root & Dual Schema Init:**
   `main.py` calls `init_db()` (`Base.metadata.create_all`) on startup alongside `entrypoint.sh` running `alembic upgrade head`, creating potential schema drift risk if misused.
