# QPE Market-Data Architecture

**Document ID:** QPE-MDA-011  
**Phase:** Phase 4 — Market-Data Infrastructure  
**Date:** 2026-12-06  

---

## 1. Architecture Overview
QPE decouples quantitative engines from vendor schemas via `MarketDataProviderAdapter` (`backend/app/market_data/adapters.py`), `ProviderRegistry`, `MarketDataCache` (`cache.py`), deterministic quality validation (`quality.py`), corporate-action adjustments (`adjustments.py`), exchange calendars (`calendars.py`), and SHA-256 dataset snapshots (`snapshot_service.py`, `manifest.py`).

## 2. Provider Contract & Registry
- **Active Provider:** `CSVUploadAdapter` (`csv_upload`, `is_live=False`, `licensing_mode="user_supplied"`).
- **Test Provider:** `DeterministicMockProviderAdapter` (`mock_deterministic`, zero network calls, supports fault injection).
- **Live External Providers:** None currently configured or purchased. `GET /api/v1/market-data/providers` explicitly reports `live_provider_configured: false`.
- **Fail-Closed Policy:** `ProviderRegistry.get(provider_id)` raises `ProviderUnsupportedError` if a provider is unconfigured and **never** silently substitutes another provider.

## 3. Data Flow & Normalized Schema
`Provider / CSV` → `NormalizedPriceBar` (`date, ticker, market, currency, close, open, high, low, adj_close, volume, timezone`) → `audit_market_data_quality()` → PostgreSQL/SQLite (`datasets`, `dataset_assets`, `price_bars`) → `DatasetSnapshotModel` (`manifest_sha256`).

## 4. Provenance Model
Exposed via `GET /api/v1/market-data/datasets/{dataset_id}/provenance` (`get_dataset_provenance()`):
`provider_name`, `provider_version` (from `provider_registry` when registered), `is_live_provider`, `source_identifier`, `retrieved_at`, `requested_start`/`requested_end` (`null` for user-uploaded CSVs), `actual_start`, `actual_end`, `symbols`, `exchanges`, `currencies`, `interval` (`1d`), `price_adjustment_policy`, `corporate_action_policy`, `point_in_time_status`, `calendar_version`, `timezone` (exchange calendar timezone), `dataset_hash`, `transformation_version`, `snapshot_count`, and `survivorship_note`.

## 5. Cache Strategy (`cache.py`)
- Thread-safe bounded LRU+TTL (`MarketDataCache`, no Redis required).
- Integrated into `service.py` (`query_dataset()` and `fetch_provider_bars()`), with invalidation on `clear_dataset_registry()`, dataset eviction, and `add_corporate_actions_service()`.
- SHA-256 cache key isolates `(provider_id, symbol, market, start_date, end_date, interval, price_adjustment_policy, dataset_id)`.
- Returns `CacheLookupResult(hit, stale, key, value, age_seconds)` and propagates `from_cache` / `cache_hit` / `cache_stale` so cached responses are never misrepresented as fresh provider fetches.

## 6. Reliability & Retry Policy
`execute_with_retry()` (with injectable `jitter_fn` and `sleep_fn`) is wired into `service.fetch_provider_bars()` and applies bounded exponential backoff + jitter exclusively to transient `ProviderError` subclasses (`ProviderTimeoutError`, `ProviderRateLimitError`, `ProviderConnectionError`). Permanent errors (`ProviderAuthError`, `ProviderInvalidResponseError`, `ProviderUnsupportedError`) fail immediately.

## 7. Corporate Actions, PIT & Survivorship Limitations
- Split/reverse-split backward-proportional adjustment and CRSP dividend reinvestment are implemented in `adjustments.py` and integrated into `backtesting/data.py` (`prepare_backtest_data`) and `snapshot_service.py`. Note: `adjusted_df` computes `adj_close` (and `adj_open`/`adj_high`/`adj_low`/`adj_volume` when OHLCV columns are present), while `backtesting/data.py` uses `adj_close`.
- Strict PIT filtering (`point_in_time.py`) excludes future-announced events (`announcement_date > as_of_date`) and fails closed when `announcement_date` is missing under `strict=True`.
- **Limitations:** User-supplied CSVs do not automatically include delisted securities, historical index constituents, or source revision timestamps; datasets carry explicit `survivorship_note` and `point_in_time_status` disclosures. No live external provider is configured yet (mock-provider validation is distinct from live external-provider validation).
- **Security:** No external provider API keys are stored in code or requested in chat; dataset provenance endpoints enforce `check_dataset_access()`.

## 8. Phase 4.1 Integration Classification
| Capability | Classification | Evidence |
|---|---|---|
| CSV Ingestion & Persistence | **IMPLEMENTED AND INTEGRATED** | `service.register_csv_dataset` → `repository` → `datasets`/`price_bars` |
| Provenance Tracking & Endpoint | **IMPLEMENTED AND INTEGRATED** | `service.get_dataset_provenance` → `GET /market-data/datasets/{id}/provenance` → `MarketDataPage.tsx` |
| `MarketDataCache` Service Integration | **IMPLEMENTED AND INTEGRATED** | `service.query_dataset` & `service.fetch_provider_bars` + invalidation hooks |
| Bounded Retry & Error Hierarchy | **IMPLEMENTED AND INTEGRATED** | `execute_with_retry` wired into `service.fetch_provider_bars` (mock-provider verified) |
| Corporate-Action Adjustments & PIT | **IMPLEMENTED AND INTEGRATED** | `adjustments.py` & `point_in_time.py` wired into `backtesting/data.py` & `snapshot_service.py` |
| 9-Rule Data-Quality Validation | **IMPLEMENTED AND INTEGRATED** | `quality.py` wired into `audit_dataset_quality_service` & `fetch_provider_bars` |
| Live External Vendor Feed | **NOT IMPLEMENTED** | Awaits owner-approved data license; `live_provider_configured: false` |
| Historical Index Constituents / Delistings | **NOT IMPLEMENTED** | Explicit survivorship limitation disclosed in provenance |
