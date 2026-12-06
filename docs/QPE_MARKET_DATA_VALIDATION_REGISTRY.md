# QPE Market-Data Validation Registry

**Document ID:** QPE-MDV-012  
**Phase:** Phase 4 — Market-Data Infrastructure  
**Date:** 2026-12-06  

---

| Rule / Control | Financial / Mathematical Rationale | Test Scenario | Expected Result | Actual Result | Status | Known Limitations |
|---|---|---|---|---|---|---|
| `DQ_OHLC_INVERSION` | High $\ge \max(\text{Open}, \text{Close})$ and Low $\le \min(\text{Open}, \text{Close})$ | Bar with `Open=105 > High=102` | `ERROR` finding; `is_valid=False` | Caught & flagged | **VERIFIED** | Only checked when optional `open`/`high`/`low` are provided. |
| `DQ_NEGATIVE_VOLUME` | Trading volume must be finite and $\ge 0$ | Bar with `volume=-50.0` | `ERROR` finding; `is_valid=False` | Caught & flagged | **VERIFIED** | Optional `volume=None` is permitted. |
| `DQ_NON_MONOTONIC_DATE` | Out-of-order timestamps risk chronology bugs | Unsorted `[2025-01-03, 2025-01-02]` | `WARNING` finding; sorted deterministically | Caught & flagged | **VERIFIED** | Emits warning once per asset series. |
| `DQ_DUPLICATE_KEY` | Duplicate `(ticker, market, date)` corrupts return alignment | Duplicate date rows | `ERROR` finding | Existing + verified | **VERIFIED** | — |
| `DQ_MISSING_SESSION` | Missing open exchange sessions (`US`/`PSX` calendars) | Gap in trading dates | `WARNING` finding | Existing + verified | **VERIFIED** | US/PSX holiday calendars only. |
| `DQ_PRICE_DISCONTINUITY` | Large jump ($\ge 35\%$) without corporate action | Jump without CA | `WARNING` (never silently deleted) | Existing + verified | **VERIFIED** | Threshold configurable. |
| `MarketDataCache` isolation & TTL | Prevent mixing `raw` vs `total_return` or stale reads | Service `query_dataset` + `fetch_provider_bars` + invalidation | Policy miss; TTL stale flag; invalidation clears symbol | Exact match | **IMPLEMENTED AND INTEGRATED** | Process-local in-memory cache. |
| `execute_with_retry` | Retry transient timeouts; fail fast on auth errors | `fetch_provider_bars` with `DeterministicMockProviderAdapter` | Timeout succeeds on 3rd try with injectable jitter; Auth fails on 1st try | Exact match | **IMPLEMENTED AND INTEGRATED** | Mock-provider verified; live vendor not yet configured. |
| Split/div adjustment & strict PIT | Prevent look-ahead from future `announcement_date` | Forward/reverse split, cash div, cancelled CA, `prepare_backtest_data` | Hand-calculated returns match; strict PIT fails closed on unverified/future CA | Exact match | **IMPLEMENTED AND INTEGRATED** | Requires user/provider `announcement_date`. |
