# QPE Backtesting Validation Registry

**Document ID:** QPE-BVR-015  
**Phase:** Phase 5 — Institutional-Grade Backtesting & Research Reliability  
**Date:** 2026-12-06

---

| Capability / Control | Validation Method | Test Evidence | Status |
|---|---|---|---|
| Signal/Execution Timing & Look-Ahead Prevention | Mutating future prices $\ge t$ leaves walk-forward weights at $t$ identical | `test_signal_execution_timing_and_lookahead_prevention` | **VERIFIED** |
| Itemized Transaction Costs (Commission, Exchange, Tax, Fixed, Per-Asset) | Hand-calculated `Decimal` breakdown vs `calculate_detailed_transaction_costs` | `test_itemized_transaction_cost_and_slippage_impact_accounting` | **VERIFIED** |
| Slippage, Half-Spread & $\sqrt{\text{ADV}}$ Impact | Hand-calculated slippage + impact with/without volume | `test_itemized_transaction_cost_and_slippage_impact_accounting` | **VERIFIED** |
| Liquidity Participation & Missing Volume Warnings | `25%` participation vs `10%` cap + `volume=None` | `test_liquidity_constraints_and_missing_volume` | **VERIFIED** |
| Portfolio Cash Reconciliation | `60%` invested / `40%` cash invariant check | `test_portfolio_cash_reconciliation_and_partial_investment` | **VERIFIED** |
| Hand-Calculated CAGR (`n_periods / periods_per_year`) & Benchmark Metrics | Exact `252`-period `+21%` return yields `0.21` CAGR | `test_cagr_hand_calculated_and_benchmark_metrics` | **VERIFIED** |
| Turnover & Failed Optimizer Fail-Loud | `0.30` turnover; tiny/degenerate window raises `OptimizationError`/`ValueError` | `test_turnover_and_failed_optimizer_raises` | **VERIFIED** |
| Reproducibility, Disclosures & PIT Corporate Actions | `execute_backtest()` deterministic across runs + disclosures + PIT split | `test_execute_backtest_reproducibility_disclosures_and_pit_ca` | **VERIFIED** |
| Existing Backtesting Engine & API Regression Suite | 21 existing unit & API tests | `test_backtesting_engine.py` (14), `test_backtesting_api.py` (7) | **VERIFIED** |
