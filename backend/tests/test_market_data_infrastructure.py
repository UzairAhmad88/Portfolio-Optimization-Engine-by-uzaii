"""
Comprehensive Phase 4 Market-Data Infrastructure & Data Integrity Tests:
- Provider abstraction, registry isolation, CSV backward compatibility, and deterministic mock.
- Reliability: bounded retry on transient errors, immediate fail on permanent errors, malformed/empty handling.
- MarketDataCache: deterministic keys, provider/policy isolation, TTL expiry, invalidation, LRU eviction.
- Data quality: OHLC Open/High/Low/Close geometry, negative volume, non-monotonic dates, discontinuities.
- Corporate actions & PIT integrity.
- API endpoints: /market-data/providers and /market-data/datasets/{id}/provenance.
"""

from __future__ import annotations

from datetime import date
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.market_data.adapters import (
    CSVUploadAdapter,
    DeterministicMockProviderAdapter,
    MarketDataRequest,
    ProviderAuthError,
    ProviderInvalidResponseError,
    ProviderRegistry,
    ProviderTimeoutError,
    ProviderUnsupportedError,
    execute_with_retry,
)
from app.market_data.adjustments import AdjustmentPolicy, calculate_split_and_dividend_factors
from app.market_data.cache import MarketDataCache
from app.market_data.corporate_actions import CorporateActionEvent, CorporateActionType
from app.market_data.point_in_time import PointInTimeCutoff, PointInTimeStatus, filter_point_in_time_actions
from app.market_data.quality import AnomalySeverity, audit_market_data_quality
from app.market_data.service import register_csv_dataset


def test_provider_registry_no_silent_substitution_and_csv_compat():
    reg = ProviderRegistry()
    csv_adapter = reg.get("csv_upload")
    assert isinstance(csv_adapter, CSVUploadAdapter)
    assert csv_adapter.capabilities.is_live is False
    assert csv_adapter.fetch_price_bars("AAPL", "US", date(2025, 1, 1), date(2025, 1, 10)) == []

    with pytest.raises(ProviderUnsupportedError):
        reg.get("unconfigured_vendor")


def test_mock_provider_normalized_schema_and_unsupported_params():
    mock = DeterministicMockProviderAdapter()
    req = MarketDataRequest(symbol=" aapl ", market=" us ", start_date=date(2025, 1, 2), end_date=date(2025, 1, 10))
    res = mock.fetch_normalized(req)
    assert res.provider_id == "mock_deterministic"
    assert len(res.bars) >= 5
    assert all(b.ticker == "AAPL" and b.market == "US" and b.currency == "USD" for b in res.bars)
    assert res.actual_start == res.bars[0].date.isoformat()
    assert res.actual_end == res.bars[-1].date.isoformat()

    # Unsupported interval fails explicitly
    with pytest.raises(ProviderUnsupportedError):
        mock.fetch_normalized(
            MarketDataRequest(symbol="AAPL", market="US", start_date=date(2025, 1, 2), end_date=date(2025, 1, 10), interval="1m")
        )

    # Empty response emits explicit warning
    empty_mock = DeterministicMockProviderAdapter(failure_mode="empty")
    empty_res = empty_mock.fetch_normalized(req)
    assert empty_res.bars == []
    assert any("0 bars" in w for w in empty_res.warnings)

    # Malformed bar raises ProviderInvalidResponseError
    bad_mock = DeterministicMockProviderAdapter(failure_mode="malformed")
    with pytest.raises(ProviderInvalidResponseError):
        bad_mock.fetch_normalized(req)


def test_retry_bounded_transient_vs_permanent_failures():
    # Transient timeout succeeds on 3rd attempt (fail_first_n=2)
    transient_mock = DeterministicMockProviderAdapter(failure_mode="timeout", fail_first_n=2)
    sleeps: list[float] = []
    res = execute_with_retry(
        lambda: transient_mock.fetch_price_bars("AAPL", "US", date(2025, 1, 2), date(2025, 1, 6)),
        max_retries=3,
        base_delay_seconds=0.01,
        jitter=False,
        sleep_fn=sleeps.append,
    )
    assert len(res) >= 1
    assert transient_mock.call_count == 3
    assert sleeps == [0.01, 0.02]

    # Exhausting max_retries raises ProviderTimeoutError
    always_timeout = DeterministicMockProviderAdapter(failure_mode="timeout", fail_first_n=0)
    with pytest.raises(ProviderTimeoutError):
        execute_with_retry(
            lambda: always_timeout.fetch_price_bars("AAPL", "US", date(2025, 1, 2), date(2025, 1, 6)),
            max_retries=2,
            sleep_fn=lambda _: None,
        )
    assert always_timeout.call_count == 3

    # Permanent auth error is NEVER retried
    auth_fail = DeterministicMockProviderAdapter(failure_mode="auth")
    with pytest.raises(ProviderAuthError):
        execute_with_retry(
            lambda: auth_fail.fetch_price_bars("AAPL", "US", date(2025, 1, 2), date(2025, 1, 6)),
            max_retries=3,
            sleep_fn=lambda _: None,
        )
    assert auth_fail.call_count == 1


def test_market_data_cache_isolation_ttl_and_invalidation():
    clock = [100.0]
    cache = MarketDataCache(max_entries=2, ttl_seconds=10.0)

    k1 = cache.set(
        provider_id="csv_upload", symbol="AAPL", market="US",
        start_date="2025-01-01", end_date="2025-01-31",
        price_adjustment_policy="raw", value=[1, 2, 3], now_fn=lambda: clock[0],
    )
    # Different adjustment policy must miss
    miss_policy = cache.get(
        provider_id="csv_upload", symbol="AAPL", market="US",
        start_date="2025-01-01", end_date="2025-01-31",
        price_adjustment_policy="total_return", now_fn=lambda: clock[0],
    )
    assert miss_policy.hit is False
    assert miss_policy.key != k1

    # Same key hits while fresh
    hit = cache.get(
        provider_id="csv_upload", symbol="AAPL", market="US",
        start_date="2025-01-01", end_date="2025-01-31",
        price_adjustment_policy="raw", now_fn=lambda: clock[0],
    )
    assert hit.hit is True and hit.stale is False and hit.value == [1, 2, 3]

    # Advance past TTL -> miss when allow_stale=False, stale hit when allow_stale=True
    clock[0] = 115.0
    stale_hit = cache.get(
        provider_id="csv_upload", symbol="AAPL", market="US",
        start_date="2025-01-01", end_date="2025-01-31",
        price_adjustment_policy="raw", allow_stale=True, now_fn=lambda: clock[0],
    )
    assert stale_hit.hit is True and stale_hit.stale is True

    expired_miss = cache.get(
        provider_id="csv_upload", symbol="AAPL", market="US",
        start_date="2025-01-01", end_date="2025-01-31",
        price_adjustment_policy="raw", allow_stale=False, now_fn=lambda: clock[0],
    )
    assert expired_miss.hit is False and expired_miss.stale is True

    # Invalidation
    cache.set(provider_id="mock", symbol="MSFT", market="US", start_date="2025-01-01", end_date="2025-01-10", value="x", now_fn=lambda: clock[0])
    assert cache.invalidate_symbol("MSFT", "US") == 1


def test_quality_audit_ohlc_open_negative_volume_and_non_monotonic():
    bars = [
        {"date": date(2025, 1, 3), "ticker": "AAPL", "market": "US", "currency": "USD", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1000.0},
        # Out-of-order earlier date + High < Open + negative volume
        {"date": date(2025, 1, 2), "ticker": "AAPL", "market": "US", "currency": "USD", "open": 105.0, "high": 102.0, "low": 98.0, "close": 100.0, "volume": -50.0},
    ]
    rep = audit_market_data_quality(bars)
    rule_ids = {f.rule_id for f in rep.findings}
    assert "DQ_NON_MONOTONIC_DATE" in rule_ids
    assert "DQ_OHLC_INVERSION" in rule_ids
    assert "DQ_NEGATIVE_VOLUME" in rule_ids
    assert rep.is_valid is False


def test_split_and_dividend_adjustment_and_pit_filtering():
    import pandas as pd

    dates = [date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6)]
    raw_close = pd.Series([100.0, 100.0, 50.0], index=dates)
    split_ev = CorporateActionEvent(
        event_id="ca-split-1", asset_id="AAPL:US", ticker="AAPL", market="US",
        event_type=CorporateActionType.STOCK_SPLIT, effective_date=date(2025, 1, 6),
        announcement_date=date(2024, 12, 20), value=2.0, currency="USD", source="test",
    )
    factors = calculate_split_and_dividend_factors(dates, raw_close, [split_ev], AdjustmentPolicy())
    # Pre-split dates scaled by 0.5 so adjusted close is continuous [50, 50, 50]
    assert factors.loc[date(2025, 1, 2), "split_factor"] == pytest.approx(0.5)
    assert factors.loc[date(2025, 1, 6), "split_factor"] == pytest.approx(1.0)

    # Strict PIT excludes future-announced event
    future_ev = CorporateActionEvent(
        event_id="ca-future", asset_id="AAPL:US", ticker="AAPL", market="US",
        event_type=CorporateActionType.CASH_DIVIDEND, effective_date=date(2025, 1, 6),
        announcement_date=date(2025, 1, 10), value=1.0, currency="USD", source="test",
    )
    eligible, audit = filter_point_in_time_actions(
        [split_ev, future_ev],
        PointInTimeCutoff(as_of_date=date(2025, 1, 6), strict=True),
    )
    assert [e.event_id for e in eligible] == ["ca-split-1"]
    assert audit.status == PointInTimeStatus.VERIFIED_PASS
    assert audit.excluded_future_actions_count == 1


def test_providers_and_provenance_api_endpoints():
    client = TestClient(app)
    r_prov = client.get("/api/v1/market-data/providers")
    assert r_prov.status_code == 200
    data = r_prov.json()
    assert data["live_provider_configured"] is False
    assert any(p["provider_id"] == "csv_upload" for p in data["providers"])

    csv_bytes = b"date,ticker,market,close,currency\n2025-01-02,AAPL,US,150.0,USD\n2025-01-03,AAPL,US,152.0,USD\n"
    ds = register_csv_dataset(csv_bytes, filename="prov_test.csv")
    r_ds_prov = client.get(f"/api/v1/market-data/datasets/{ds['dataset_id']}/provenance")
    assert r_ds_prov.status_code == 200
    prov = r_ds_prov.json()
    assert prov["provider_name"] == "csv_upload"
    assert prov["actual_start"] == "2025-01-02"
    assert prov["actual_end"] == "2025-01-03"
    assert prov["dataset_hash"] == ds["content_sha256"]
    assert prov["requested_start"] is None
    assert prov["requested_end"] is None
    assert prov["provider_version"] == "1.0"
    assert prov["timezone"] == "America/New_York"
    assert "survivorship" in prov["survivorship_note"].lower()

    # Missing dataset returns 404
    r_missing = client.get("/api/v1/market-data/datasets/non-existent-dataset-id/provenance")
    assert r_missing.status_code == 404


def test_service_layer_cache_and_invalidation_integration():
    from app.market_data.cache import market_data_cache
    from app.market_data.service import (
        add_corporate_actions_service,
        clear_dataset_registry,
        query_dataset,
    )

    clear_dataset_registry()
    market_data_cache.clear()
    csv_bytes = (
        b"date,ticker,market,close,currency\n"
        b"2025-01-02,AAPL,US,150.0,USD\n"
        b"2025-01-03,AAPL,US,152.0,USD\n"
    )
    ds = register_csv_dataset(csv_bytes, filename="cache_integ.csv")
    ds_id = ds["dataset_id"]

    s0 = market_data_cache.stats()

    # First query misses cache; second hits cache
    res1 = query_dataset(ds_id, date(2025, 1, 2), date(2025, 1, 3), tickers=["AAPL"], market="US")
    assert res1["row_count"] == 2
    s1 = market_data_cache.stats()
    assert s1["misses"] == s0["misses"] + 1
    assert s1["hits"] == s0["hits"]

    res2 = query_dataset(ds_id, date(2025, 1, 2), date(2025, 1, 3), tickers=["AAPL"], market="US")
    assert res2["row_count"] == 2
    s2 = market_data_cache.stats()
    assert s2["hits"] == s1["hits"] + 1

    # Different date range must miss cache (date isolation)
    res3 = query_dataset(ds_id, date(2025, 1, 2), date(2025, 1, 2), tickers=["AAPL"], market="US")
    assert res3["row_count"] == 1
    s3 = market_data_cache.stats()
    assert s3["misses"] == s2["misses"] + 1

    # Adding a corporate action invalidates symbol cache entries
    add_corporate_actions_service(
        [
            {
                "asset_id": "AAPL:US",
                "ticker": "AAPL",
                "market": "US",
                "event_type": "cash_dividend",
                "effective_date": "2025-01-03",
                "announcement_date": "2024-12-20",
                "value": 0.5,
                "currency": "USD",
                "source": "test",
            }
        ],
        dataset_id=ds_id,
    )
    res4 = query_dataset(ds_id, date(2025, 1, 2), date(2025, 1, 3), tickers=["AAPL"], market="US")
    assert res4["row_count"] == 2
    s4 = market_data_cache.stats()
    assert s4["misses"] == s3["misses"] + 1


def test_fetch_provider_bars_retry_cache_and_quality_boundary():
    from app.market_data.adapters import provider_registry
    from app.market_data.cache import market_data_cache
    from app.market_data.service import fetch_provider_bars

    market_data_cache.clear()
    mock_transient = DeterministicMockProviderAdapter(failure_mode="timeout", fail_first_n=2)
    provider_registry.register(mock_transient)
    try:
        req = MarketDataRequest(
            symbol="AAPL",
            market="US",
            start_date=date(2025, 1, 2),
            end_date=date(2025, 1, 8),
        )
        sleeps: list[float] = []
        res1 = fetch_provider_bars(
            "mock_deterministic",
            req,
            max_retries=3,
            base_delay_seconds=0.01,
            jitter=True,
            jitter_fn=lambda: 0.5,
            sleep_fn=sleeps.append,
        )
        assert res1["from_cache"] is False
        assert res1["cache_hit"] is False
        assert mock_transient.call_count == 3
        assert sleeps == [0.01 * 0.75, 0.02 * 0.75]
        assert res1["quality_report"]["is_valid"] is True
        assert len(res1["bars"]) >= 4

        # Second call hits MarketDataCache without calling provider again, and marks from_cache=True
        res2 = fetch_provider_bars("mock_deterministic", req)
        assert res2["from_cache"] is True
        assert res2["cache_hit"] is True
        assert res2["cache_stale"] is False
        assert mock_transient.call_count == 3

        # Permanent auth failure fails immediately without retry
        auth_mock = DeterministicMockProviderAdapter(failure_mode="auth")
        provider_registry.register(auth_mock)
        with pytest.raises(ProviderAuthError):
            fetch_provider_bars("mock_deterministic", req, use_cache=False, sleep_fn=lambda _: None)
        assert auth_mock.call_count == 1
    finally:
        provider_registry._providers.pop("mock_deterministic", None)
        market_data_cache.clear()


def test_corporate_actions_comprehensive_synthetic_returns():
    import pandas as pd
    from app.market_data.adjustments import adjust_ohlcv_series, calculate_discrete_returns
    from app.market_data.corporate_actions import CorporateActionStatus

    # Hand-calculated synthetic series:
    # Day 1 (Jan 2): Close = 100
    # Day 2 (Jan 3): 2:1 forward split, Close = 55 -> return = (55 - 100/2)/(100/2) = +10%
    # Day 3 (Jan 6): $5 cash dividend, Close = 50 -> total return = (50 + 5 - 55)/55 = 0%, price return = (50 - 55)/55 = -9.090909%
    # Day 4 (Jan 7): 1:2 reverse split (k=0.5), Close = 110 -> return = (110 - 50/0.5)/(50/0.5) = +10%
    df = pd.DataFrame(
        {
            "date": [date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7)],
            "open": [99.0, 54.0, 51.0, 108.0],
            "high": [101.0, 56.0, 52.0, 112.0],
            "low": [98.0, 53.0, 49.0, 107.0],
            "close": [100.0, 55.0, 50.0, 110.0],
            "volume": [1000.0, 2000.0, 2000.0, 1000.0],
        }
    )
    events = [
        CorporateActionEvent(
            event_id="ev-split", asset_id="SYN:US", ticker="SYN", market="US",
            event_type=CorporateActionType.STOCK_SPLIT, effective_date=date(2025, 1, 3),
            announcement_date=date(2024, 12, 15), value=2.0, currency="USD", source="test",
        ),
        CorporateActionEvent(
            event_id="ev-div", asset_id="SYN:US", ticker="SYN", market="US",
            event_type=CorporateActionType.CASH_DIVIDEND, effective_date=date(2025, 1, 6),
            announcement_date=date(2024, 12, 20), value=5.0, currency="USD", source="test",
        ),
        CorporateActionEvent(
            event_id="ev-rev", asset_id="SYN:US", ticker="SYN", market="US",
            event_type=CorporateActionType.REVERSE_SPLIT, effective_date=date(2025, 1, 7),
            announcement_date=date(2024, 12, 25), value=0.5, currency="USD", source="test",
        ),
        # Superseded/cancelled event must be ignored
        CorporateActionEvent(
            event_id="ev-cancelled", asset_id="SYN:US", ticker="SYN", market="US",
            event_type=CorporateActionType.STOCK_SPLIT, effective_date=date(2025, 1, 3),
            announcement_date=date(2024, 12, 10), value=10.0, currency="USD", source="test",
            status=CorporateActionStatus.CANCELLED,
        ),
    ]

    tot_ret = calculate_discrete_returns(df, events, return_type="total")
    price_ret = calculate_discrete_returns(df, events, return_type="price")
    assert tot_ret.iloc[1] == pytest.approx(0.10)
    assert tot_ret.iloc[2] == pytest.approx(0.0)
    assert tot_ret.iloc[3] == pytest.approx(0.10)
    assert price_ret.iloc[2] == pytest.approx(-5.0 / 55.0)

    # Adjusted OHLCV preserves raw_df unmutated and scales adj_close consistently with total returns
    adj_df, _ = adjust_ohlcv_series(df, events, policy=AdjustmentPolicy(adjust_dividends=True))
    assert df["close"].tolist() == [100.0, 55.0, 50.0, 110.0]
    adj_rets = adj_df["adj_close"].pct_change()
    assert adj_rets.iloc[1] == pytest.approx(0.10)
    assert adj_rets.iloc[2] == pytest.approx(0.0)
    assert adj_rets.iloc[3] == pytest.approx(0.10)


def test_backtesting_workflow_enforces_pit_and_prevents_double_adjustment():
    from app.backtesting.data import prepare_backtest_data
    from app.db.models import UserModel
    from app.db.session import get_db_session
    from app.market_data.service import add_corporate_actions_service, clear_dataset_registry

    clear_dataset_registry()
    csv_bytes = (
        b"date,ticker,market,close,adjusted_close,currency\n"
        b"2025-01-02,AAPL,US,100.0,50.0,USD\n"
        b"2025-01-03,AAPL,US,100.0,50.0,USD\n"
        b"2025-01-06,AAPL,US,50.0,50.0,USD\n"
    )
    ds = register_csv_dataset(csv_bytes, filename="pit_bt.csv")
    ds_id = ds["dataset_id"]
    test_user = UserModel(id="pit-test-user", email="pit@test.local", hashed_password="x", role="admin")

    # Register a split effective Jan 6, announced Jan 10 (future relative to Jan 6 cutoff)
    add_corporate_actions_service(
        [
            {
                "asset_id": "AAPL:US",
                "ticker": "AAPL",
                "market": "US",
                "event_type": "stock_split",
                "effective_date": "2025-01-06",
                "announcement_date": "2025-01-10",
                "value": 2.0,
                "currency": "USD",
                "source": "test",
                "is_point_in_time_verified": True,
            }
        ],
        dataset_id=ds_id,
    )

    with get_db_session() as session:
        # With as_of_date=2025-01-06 and strict_pit=True, the Jan 10 announcement is excluded!
        # Furthermore, because CSV had divergent adjusted_close (50 vs 100) and no eligible CA as of Jan 6,
        # strict_pit fails closed rather than silently leaking or double-adjusting.
        with pytest.raises(ValueError, match="Strict"):
            prepare_backtest_data(
                dataset_id=ds_id,
                requested_assets=["AAPL:US"],
                start_date=None,
                end_date=None,
                user=test_user,
                session=session,
                use_point_in_time=True,
                as_of_date=date(2025, 1, 6),
                strict_pit=True,
            )

        # With as_of_date=2025-01-12, the Jan 10 announcement is known -> strict_pit passes and uses raw close * factor (no double adjustment!)
        mat, resolved_ids, currency, ppy, warnings = prepare_backtest_data(
            dataset_id=ds_id,
            requested_assets=["AAPL:US"],
            start_date=None,
            end_date=None,
            user=test_user,
            session=session,
            use_point_in_time=True,
            as_of_date=date(2025, 1, 12),
            strict_pit=True,
        )
        assert currency == "USD"
        assert mat["AAPL:US"].tolist() == pytest.approx([50.0, 50.0, 50.0])


def test_data_quality_propagation_preserves_unusual_observations():
    from app.market_data.service import audit_dataset_quality_service, clear_dataset_registry

    clear_dataset_registry()
    # 50% jump without CA triggers WARNING (DQ_PRICE_DISCONTINUITY), not silent removal
    csv_bytes = (
        b"date,ticker,market,close,currency\n"
        b"2025-01-02,AAPL,US,100.0,USD\n"
        b"2025-01-03,AAPL,US,150.0,USD\n"
    )
    ds = register_csv_dataset(csv_bytes, filename="dq_prop.csv")
    rep = audit_dataset_quality_service(ds["dataset_id"])
    assert rep["is_valid"] is True  # warnings do not invalidate dataset
    assert rep["error_count"] == 0
    assert rep["warning_count"] >= 1
    assert any(f["rule_id"] == "DQ_PRICE_DISCONTINUITY" and f["severity"] == "warning" for f in rep["findings"])
