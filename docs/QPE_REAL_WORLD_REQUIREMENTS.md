# QPE Real-World Product Requirements

**Document ID:** QPE-REQ-003  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. Product Scope & Boundaries

QPE is a **quantitative portfolio research, optimization, backtesting, risk analysis, and institutional reporting platform** for decision support and academic/institutional research.

**Explicit Non-Goals & Regulatory Boundaries:**
- QPE does **not** provide personalized investment advice or fiduciary portfolio management.
- QPE does **not** connect to live brokerages, route real-money orders, or execute trades.
- All backtests, Monte Carlo simulations, and Almgren-Chriss execution trajectories represent **hypothetical/simulated research** and must carry explicit disclaimers.

---

## 2. Target User Personas

| Persona | Primary Needs | Key QPE Modules |
|---|---|---|
| **Primary Persona: Independent Quantitative Portfolio Researcher / Analyst** | Reproducible CSV/market-data ingestion, saved multi-asset portfolios, Markowitz/BL/HRP optimization, walk-forward backtests with realistic friction, overfitting diagnostics (PBO/DSR), and PDF tear sheets. | Market Data, Portfolio Setup, Optimization, Backtesting, Research Lab, Reports |
| **Secondary: Quantitative Finance Student / Academic** | Transparent mathematical formulations, analytical diagnostics, efficient frontier visualization, and educational clarity on assumptions/warnings. | Optimization, Efficient Frontier, Risk Analytics, Copula, Regime Switching |
| **Tertiary: Institutional Research Team / PM** | Multi-user data isolation, immutable SHA-256 dataset snapshots, experiment versioning, audit trails, and publication-grade PDF dossiers. | Snapshots, Research Lab, Brinson Attribution, Reports, Auth/RBAC |

---

## 3. Core End-to-End Workflows

### Workflow W1: Account Access & Session Security
- **Goal:** Register, authenticate, and access isolated user workspace.
- **Input:** Email, password (`>=8` chars), full name.
- **Processing:** `bcrypt` password hashing (12 rounds), JWT HS256 issuance (HttpOnly cookie + Bearer token), rate-limiting on failed logins.
- **Output:** Authenticated session and scoped user profile (`/api/v1/auth/me`).
- **Error Conditions:** 401 on invalid/expired token, 429 on brute-force lockout, 409 on duplicate email.
- **Acceptance Criteria:** User cannot access another user's datasets, portfolios, backtests, or reports (403/404 enforced server-side).

### Workflow W2: Market Data Ingestion, Validation & Snapshot Pinning
- **Goal:** Upload or fetch historical OHLCV market data with verifiable provenance.
- **Input:** CSV file (or future provider query) with `date, ticker, market, close, currency` (+ optional `open, high, low, adj_close, volume`).
- **Processing:** Deterministic schema & quality audit (`quality.py`), exchange calendar alignment (`US`, `PSX`), corporate actions linkage, SHA-256 snapshot freeze.
- **Output:** Registered `dataset_id`, quality audit report, immutable `snapshot_id`.
- **Error Conditions:** 400 malformed CSV, 413 >10 MB, 415 non-CSV, 422 zero valid rows.
- **Acceptance Criteria:** Every bar is stored with zero silent forward-filling; snapshot SHA-256 verifies cleanly against frozen payload.

### Workflow W3: Persistent Portfolio Definition & Management *(Currently Broken — No DB Table)*
- **Goal:** Create, save, retrieve, edit, and delete named investment portfolios with asset universe and constraints.
- **Input:** Portfolio name, `dataset_id`, asset list, target weights or constraint bounds (`min_weight`, `max_weight`, `allow_short`, `max_gross_exposure`).
- **Processing:** Server-side validation against dataset assets/dates/currencies + persistence to `portfolios` & `portfolio_allocations` tables owned by `current_user.id`.
- **Output:** Persistent `portfolio_id`, versioned configuration, validation report.
- **Acceptance Criteria:** Reloading the browser or logging in from another device retrieves all saved portfolios; cross-user access returns 403.

### Workflow W4: Portfolio Optimization & Efficient Frontier
- **Goal:** Solve constrained Min-Variance, Max-Sharpe, Target-Return, Robust, Black-Litterman, or Risk Parity allocations and inspect the efficient frontier.
- **Input:** Saved `portfolio_id` (or inline definition), `dataset_id` / `snapshot_id`, objective, risk-free rate, annualization settings.
- **Processing:** Synchronized return matrix (`drop_any`), covariance estimation, SLSQP / convex log-barrier / HRP solver, post-solve constraint verification.
- **Output:** Optimal weights, expected return, volatility, Sharpe, solver status, warnings, saved optimization record.
- **Acceptance Criteria:** Solver never silently hides failure; infeasible constraints return explicit diagnostics; results are reproducible from `snapshot_id`.

### Workflow W5: Walk-Forward Backtesting & Overfitting Diagnostics
- **Goal:** Simulate chronological out-of-sample portfolio performance with transaction costs, slippage, and rebalancing, then test for overfitting.
- **Input:** Strategy type (`target_weights`, `equal_weight`, `walk_forward_optimization`), rebalance frequency, bps costs/slippage, training/test windows, `snapshot_id`.
- **Processing:** Chronological simulation with drift, rebalance events, net vs gross equity curves; optional CSCV/PBO/DSR analysis across candidate runs.
- **Output:** Persisted `backtest_id`, summary KPIs, equity curve, rebalance log, PBO/DSR diagnostics.
- **Acceptance Criteria:** Zero look-ahead leakage; walk-forward optimization produces genuine optimized weights (not silent `1/N` fallback); solver failures surface warnings.

### Workflow W6: Institutional Reporting & PDF Export
- **Goal:** Compile, preview, store, and export publication-grade Strategy Fact Sheets, Institutional Tear Sheets, and Research Diagnostics Annexes.
- **Input:** Completed `backtest_id`, optional `benchmark_asset` and `experiment_id`.
- **Processing:** `ReportAssemblerService` builds validated payload; Headless Chromium renders `@page` A4/Letter PDF under concurrency semaphore.
- **Output:** Interactive HTML/SVG preview + downloadable `%PDF-` binary + persisted report metadata.
- **Acceptance Criteria:** PDF metrics match stored `backtest_runs` metrics 1:1; unauthorized users cannot download another user's report.

---

## 4. Non-Functional Requirements

| Category | Target Requirement |
|---|---|
| **Correctness** | All numerical outputs validated against analytical solutions or independent reference tests; no silent `except Exception` fallbacks. |
| **Security** | Fail-closed prod secrets; bcrypt >=12 rounds; JWT expiry + revocation; server-side ownership checks on every entity; redacted logs. |
| **Performance** | Sync API < 2s for standard optimization/backtest (<50 assets, <10 yrs); PDF render < 10s with bounded concurrency; async jobs for >10k Monte Carlo paths or large frontiers. |
| **Availability & Recovery** | RPO <= 24h (daily automated `pg_dump` + WAL archiving in prod); RTO <= 2h; verified restore drill prior to launch. |
| **Usability & Compliance** | Explicit simulated/hypothetical disclaimers on all backtest, execution, and PDF outputs; clear units (%, bps, annualized) and accessible forms. |
