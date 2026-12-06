# QPE Execution Cost, Slippage & Liquidity Model

**Document ID:** QPE-ECM-014  
**Phase:** Phase 5 — Institutional-Grade Backtesting & Research Reliability  
**Date:** 2026-12-06

---

## 1. Transaction Cost Model (`TransactionCostConfig`)
All costs are computed in `Decimal` precision across per-asset traded notionals (`abs(w_target - w_pre) * V_pre`) without double-counting:
- **Commission (`commission_bps` or `per_asset_fee_bps[asset]`):** Proportional fee in basis points (`traded_notional * bps / 10,000`).
- **Exchange / Clearing Fee (`exchange_fee_bps`):** Optional proportional fee in bps.
- **Transaction Tax (`tax_bps`):** Optional proportional tax in bps.
- **Fixed Per-Trade Fee (`fixed_fee_per_trade`):** Optional flat currency fee applied once per traded asset leg with `traded_notional > 0`.

## 2. Slippage & Market-Impact Model (`SlippageAndImpactConfig`)
- **Fixed Slippage (`fixed_slippage_bps`):** Baseline proportional execution drag in bps.
- **Parametric Half-Spread (`spread_bps`):** Applies `0.5 * spread_bps` to one-way traded notional.
- **Square-Root Volume Impact (`impact_coeff_bps`):** When daily dollar volume $DV_i = P_i \cdot V_i > 0$ is available, adds $\text{impact\_coeff\_bps} \cdot \sqrt{\text{notional}_i / DV_i}$ bps. When volume is missing, impact is `0.0` (not fabricated).

## 3. Liquidity & Capacity (`assess_order_liquidity`)
- When `max_participation_rate` is configured (e.g., `0.10` = 10% ADV), any order exceeding `max_participation_rate * dollar_volume`—or any order on an asset with missing/zero volume—emits an explicit `liquidity_warnings` notice surfaced in `RebalanceEvent` and `BacktestResponse.warnings`.
- **Limitation:** Daily volume alone is an approximation and does not model intraday volume profiles, limit-order queues, or market-impact decay.
