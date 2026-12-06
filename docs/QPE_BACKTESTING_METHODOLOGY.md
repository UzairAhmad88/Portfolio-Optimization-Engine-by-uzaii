# QPE Backtesting Methodology

**Document ID:** QPE-BTM-013  
**Phase:** Phase 5 — Institutional-Grade Backtesting & Research Reliability  
**Date:** 2026-12-06  
**Engine Version:** 5.0

---

## 1. Execution Timing Convention (`signal_t_minus_1_execute_t_close`)
1. **Signal / Weight Estimation:** At rebalance date $t$ (index `curr_loc`), walk-forward optimization uses strictly historical prices `prices.iloc[max(0, curr_loc - training_window) : curr_loc]`, i.e. observations strictly prior to $t$ ($[t - W, t - 1]$).
2. **Execution:** Portfolio rebalancing executes at date $t$ close (`prices.loc[d_curr]`) after earning prior-day returns over $[t-1, t]$ on drifted holdings.
3. **Return Attribution:** New target weights earn returns over $[t, t+1]$ onwards. Future prices at $\ge t$ cannot leak into weight selection at $t$.

## 2. Portfolio Accounting & Cash Reconciliation
- Portfolio equity is tracked separately on a **Gross** (pre-friction) and **Net** (post-friction) basis.
- Explicit cash balance is maintained (`cash_net = max(0.0, v_net_post * (1.0 - sum(weights)))`). Residual cash earns `0.0` return unless invested in a cash/money-market instrument.
- On every rebalance, `holdings_net + cash_net == portfolio_value_after` reconciles after deducting itemized transaction and slippage/impact costs.

## 3. Walk-Forward & Out-of-Sample Research
- Every walk-forward rebalance records `training_start_date`, `training_end_date`, `test_start_date`, `test_end_date`, `solver_status`, `solver_warnings`, and `post_weights`.
- `max_sharpe` falls back explicitly to `min_variance` (`solver_status="fallback_min_variance"`) with surfaced warnings; if both fail, `OptimizationError` is raised (never silent `1/N`).
- Walk-forward runs are classified `walk_forward_out_of_sample`; static target/equal-weight runs are classified `static_historical_simulation`.

## 4. Performance & Benchmark Analytics
- **CAGR:** Computed over `n_periods = len(daily_returns)` return intervals (`years = n_periods / periods_per_year`), preventing off-by-one bar distortion.
- **Metrics:** Cumulative return, CAGR, annualized return, annualized volatility (`ddof=1`), Sharpe ratio, Sortino ratio, max drawdown, Calmar ratio, win rate, profit factor, and benchmark-aligned `benchmark_cagr`, `tracking_error`, `information_ratio`, `beta`, and `alpha`.

## 5. Known Limitations
- Daily close-to-close execution; intraday order-book, auction imbalance, and live bid/ask quotes are unavailable.
- User-supplied CSV datasets do not automatically include delisted securities or historical index constituents (survivorship-bias disclosure surfaced in every `BacktestResponse`).
