"""Regression tests for Phase 8.2.2B.1 snapshot resolver security, ownership, and fail-closed integrity."""

from __future__ import annotations

from datetime import date
import json
from unittest.mock import patch
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.v1.snapshot_errors import snapshot_error_to_http_exception
from app.auth.security import create_access_token, hash_password
from app.backtesting.models import BacktestRequest
from app.backtesting.service import execute_backtest
from app.db.models import (
    AssetModel,
    DatasetModel,
    DatasetSnapshotModel,
    PriceBarModel,
    UserModel,
)
from app.db.session import get_db_session
from app.main import app
from app.market_data.snapshot_service import (
    SnapshotError,
    SnapshotIntegrityError,
    SnapshotNotFoundError,
    SnapshotPermissionError,
    SnapshotValidationError,
    create_dataset_snapshot,
    resolve_snapshot_price_panel,
)


def _seed_user(session, role: str = "researcher") -> UserModel:
    uid = str(uuid.uuid4())
    user = UserModel(
        id=uid,
        email=f"snap_sec_{uid[:8]}@qpe.io",
        hashed_password=hash_password("StrongPass123!"),
        full_name="Security Test User",
        role=role,
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _seed_dataset_with_bars(
    session,
    owner_id: str | None,
    *,
    is_shared: bool = False,
    tickers: tuple[str, ...] = ("AAPL", "MSFT"),
) -> str:
    ds_id = str(uuid.uuid4())
    ds = DatasetModel(
        id=ds_id,
        user_id=owner_id,
        is_shared=is_shared,
        filename=f"{ds_id[:8]}.csv",
        source_type="csv_upload",
        content_sha256="a" * 64,
        rows_examined=6,
        valid_rows=6,
        rejected_rows=0,
        status="completed",
    )
    session.add(ds)
    session.flush()

    asset_ids: dict[str, str] = {}
    for ticker in tickers:
        aid = f"{ticker}:US"
        asset_ids[ticker] = aid
        session.add(
            AssetModel(
                dataset_id=ds_id,
                asset_id=aid,
                ticker=ticker,
                market="US",
                currency="USD",
                start_date=date(2025, 1, 2),
                end_date=date(2025, 1, 6),
                observation_count=3,
            )
        )
    session.flush()

    bars = []
    for day_offset, dt in enumerate((date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))):
        for idx, ticker in enumerate(tickers):
            px = 100.0 + idx * 50.0 + day_offset * 2.0
            bars.append(
                PriceBarModel(
                    dataset_id=ds_id,
                    asset_id=asset_ids[ticker],
                    ticker=ticker,
                    market="US",
                    date=dt,
                    open=px,
                    high=px + 1.0,
                    low=px - 1.0,
                    close=px,
                    volume=1000.0,
                    currency="USD",
                )
            )
    session.add_all(bars)
    session.flush()
    return ds_id


def test_owner_and_shared_snapshot_resolution_succeed() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        other = _seed_user(session)
        priv_ds = _seed_dataset_with_bars(session, owner.id, is_shared=False)
        shared_ds = _seed_dataset_with_bars(session, owner.id, is_shared=True)

        priv_snap = create_dataset_snapshot(priv_ds, owner, session, tag="priv")
        shared_snap = create_dataset_snapshot(shared_ds, owner, session, tag="shared")
        session.flush()

        # 1 & 7: Owner resolves own snapshot with valid manifest hash & matching expected_dataset_id
        df_priv, assets_priv, currency, _, prov = resolve_snapshot_price_panel(
            priv_snap.id,
            owner,
            session,
            expected_dataset_id=priv_ds,
        )
        assert len(df_priv) == 3
        assert assets_priv == ["AAPL:US", "MSFT:US"]
        assert currency == "USD"
        assert prov["manifest_sha256"] == priv_snap.manifest_sha256

        # 14: Shared-dataset access remains supported for another authenticated user
        df_shared, _, _, _, _ = resolve_snapshot_price_panel(
            shared_snap.id,
            other,
            session,
            expected_dataset_id=shared_ds,
        )
        assert len(df_shared) == 3


def test_private_snapshot_authorization_and_orphaned_creator_checks() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        attacker = _seed_user(session)
        priv_ds = _seed_dataset_with_bars(session, owner.id, is_shared=False)
        priv_snap = create_dataset_snapshot(priv_ds, owner, session, tag="priv-only")
        session.flush()

        # 2: Attacker cannot resolve owner's private snapshot by ID
        with pytest.raises(SnapshotPermissionError) as exc_priv:
            resolve_snapshot_price_panel(priv_snap.id, attacker, session)
        assert "not authorized" in str(exc_priv.value).lower()
        assert "frozen_payload" not in str(exc_priv.value).lower()

        # 5 & 6: Deleting/nulling snapshot.user_id does NOT bypass dataset authorization
        creator = _seed_user(session)
        shared_then_private_ds = _seed_dataset_with_bars(session, owner.id, is_shared=True)
        orphan_snap = create_dataset_snapshot(shared_then_private_ds, creator, session, tag="orphan")
        session.flush()

        # Simulate dataset becoming private to `owner` and creator deleted (`snapshot.user_id = None`)
        ds_row = session.get(DatasetModel, shared_then_private_ds)
        assert ds_row is not None
        ds_row.is_shared = False
        orphan_snap.user_id = None
        session.delete(creator)
        session.flush()

        # Owner can still resolve, attacker is rejected despite snapshot.user_id is None
        df_owner, _, _, _, _ = resolve_snapshot_price_panel(
            orphan_snap.id,
            owner,
            session,
            expected_dataset_id=shared_then_private_ds,
        )
        assert len(df_owner) == 3

        with pytest.raises(SnapshotPermissionError):
            resolve_snapshot_price_panel(
                orphan_snap.id,
                attacker,
                session,
                expected_dataset_id=shared_then_private_ds,
            )


def test_same_user_cross_dataset_binding_rejected() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        ds_a = _seed_dataset_with_bars(session, owner.id)
        ds_b = _seed_dataset_with_bars(session, owner.id)
        snap_b = create_dataset_snapshot(ds_b, owner, session, tag="ds-b-snap")
        session.flush()

        # 3 & 4: Same user cannot bind ds_b's snapshot to ds_a
        with pytest.raises(SnapshotValidationError) as exc_info:
            resolve_snapshot_price_panel(
                snap_b.id,
                owner,
                session,
                expected_dataset_id=ds_a,
            )
        assert "does not belong to dataset" in str(exc_info.value)


def test_manifest_and_payload_integrity_failures_fail_closed() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        ds_id = _seed_dataset_with_bars(session, owner.id)

        # 8: Tampered frozen payload rejected
        snap_tamper = create_dataset_snapshot(ds_id, owner, session, tag="tamper")
        payload = json.loads(snap_tamper.frozen_payload_json)
        payload["price_bars"][0]["close"] = 9999.0
        snap_tamper.frozen_payload_json = json.dumps(payload)
        session.flush()
        with pytest.raises(SnapshotIntegrityError):
            resolve_snapshot_price_panel(snap_tamper.id, owner, session, expected_dataset_id=ds_id)

        # 9: Missing or malformed manifest hash rejected
        snap_bad_hash = create_dataset_snapshot(ds_id, owner, session, tag="bad-hash")
        snap_bad_hash.manifest_sha256 = ""
        session.flush()
        with pytest.raises(SnapshotIntegrityError):
            resolve_snapshot_price_panel(snap_bad_hash.id, owner, session, expected_dataset_id=ds_id)

        # 10: Missing frozen payload rejected
        snap_no_payload = create_dataset_snapshot(ds_id, owner, session, tag="no-payload")
        snap_no_payload.frozen_payload_json = None
        session.flush()
        with pytest.raises(SnapshotIntegrityError):
            resolve_snapshot_price_panel(snap_no_payload.id, owner, session, expected_dataset_id=ds_id)

        # 11: Malformed frozen payload rejected (invalid JSON & missing bar keys)
        snap_bad_json = create_dataset_snapshot(ds_id, owner, session, tag="bad-json")
        snap_bad_json.frozen_payload_json = "{not-valid-json"
        session.flush()
        with pytest.raises(SnapshotIntegrityError):
            resolve_snapshot_price_panel(snap_bad_json.id, owner, session, expected_dataset_id=ds_id)

        snap_bad_bar = create_dataset_snapshot(ds_id, owner, session, tag="bad-bar")
        bad_bar_payload = json.loads(snap_bad_bar.frozen_payload_json)
        del bad_bar_payload["price_bars"][0]["close"]
        snap_bad_bar.frozen_payload_json = json.dumps(bad_bar_payload)
        session.flush()
        with pytest.raises(SnapshotIntegrityError):
            resolve_snapshot_price_panel(snap_bad_bar.id, owner, session, expected_dataset_id=ds_id)

        # 12: Invalid price-panel structure (empty window after date filtering) rejected
        snap_valid = create_dataset_snapshot(ds_id, owner, session, tag="window-check")
        session.flush()
        with pytest.raises(SnapshotValidationError):
            resolve_snapshot_price_panel(
                snap_valid.id,
                owner,
                session,
                start_date=date(2030, 1, 1),
                expected_dataset_id=ds_id,
            )


def test_missing_or_mismatched_snapshot_never_falls_back_to_mutable_rows() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        ds_a = _seed_dataset_with_bars(session, owner.id)
        ds_b = _seed_dataset_with_bars(session, owner.id)
        snap_b = create_dataset_snapshot(ds_b, owner, session, tag="b-only")
        session.flush()

        # 13: Direct resolver raises SnapshotNotFoundError for missing snapshot
        with pytest.raises(SnapshotNotFoundError):
            resolve_snapshot_price_panel("nonexistent-snapshot-id", owner, session, expected_dataset_id=ds_a)

        # Execution boundary (`execute_backtest`) must fail closed and NEVER call `prepare_backtest_data`
        with patch("app.backtesting.service.prepare_backtest_data") as mock_mutable_fallback:
            req_missing = BacktestRequest(
                dataset_id=ds_a,
                name="Fail Closed Missing Snapshot",
                strategy_type="equal_weight",
                assets=["AAPL:US", "MSFT:US"],
                snapshot_id="nonexistent-snapshot-id",
            )
            with pytest.raises(SnapshotNotFoundError):
                execute_backtest(req_missing, owner, session)

            req_mismatch = BacktestRequest(
                dataset_id=ds_a,
                name="Fail Closed Mismatched Dataset",
                strategy_type="equal_weight",
                assets=["AAPL:US", "MSFT:US"],
                snapshot_id=snap_b.id,
            )
            with pytest.raises(SnapshotValidationError):
                execute_backtest(req_mismatch, owner, session)

            mock_mutable_fallback.assert_not_called()


def test_backtest_route_maps_snapshot_errors_safely_and_succeeds_on_valid_snapshot() -> None:
    with get_db_session() as session:
        owner = _seed_user(session)
        attacker = _seed_user(session)
        ds_a = _seed_dataset_with_bars(session, owner.id)
        ds_b = _seed_dataset_with_bars(session, owner.id)
        attacker_ds = _seed_dataset_with_bars(session, attacker.id)

        snap_a = create_dataset_snapshot(ds_a, owner, session, tag="api-valid-a")
        snap_b = create_dataset_snapshot(ds_b, owner, session, tag="api-valid-b")
        snap_corrupt = create_dataset_snapshot(ds_a, owner, session, tag="api-corrupt")
        corrupt_payload = json.loads(snap_corrupt.frozen_payload_json)
        corrupt_payload["price_bars"][0]["close"] = 9999.0
        snap_corrupt.frozen_payload_json = json.dumps(corrupt_payload)
        session.commit()

        owner_id = owner.id
        owner_role = owner.role
        attacker_id = attacker.id
        attacker_role = attacker.role
        snap_a_id = snap_a.id
        snap_b_id = snap_b.id
        snap_corrupt_id = snap_corrupt.id
        snap_a_sha = snap_a.manifest_sha256

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner_id, {'role': owner_role})}"}
    attacker_headers = {"Authorization": f"Bearer {create_access_token(attacker_id, {'role': attacker_role})}"}
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    client = TestClient(app)
    try:
        # 1. Missing snapshot -> HTTP 404
        res_404 = client.post(
            "/api/v1/backtests",
            headers=owner_headers,
            json={
                "dataset_id": ds_a,
                "name": "Missing Snap",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "snapshot_id": "missing-snap-id",
            },
        )
        assert res_404.status_code == 404
        assert "not found" in res_404.json()["detail"].lower()

        # 2. Unauthorized private snapshot -> HTTP 403 without leaking payload or hashes
        res_403 = client.post(
            "/api/v1/backtests",
            headers=attacker_headers,
            json={
                "dataset_id": attacker_ds,
                "name": "Unauthorized Snap",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "snapshot_id": snap_a_id,
            },
        )
        assert res_403.status_code == 403
        detail_403 = res_403.json()["detail"]
        assert "not authorized" in detail_403.lower()
        assert snap_a_sha not in detail_403
        assert "frozen_payload" not in detail_403.lower()

        # 3. Cross-dataset snapshot mismatch -> HTTP 422
        res_422 = client.post(
            "/api/v1/backtests",
            headers=owner_headers,
            json={
                "dataset_id": ds_a,
                "name": "Mismatched Snap",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "snapshot_id": snap_b_id,
            },
        )
        assert res_422.status_code == 422
        assert "does not belong to dataset" in res_422.json()["detail"]

        # 4. Corrupted snapshot integrity -> HTTP 409 without leaking payload or hashes
        res_409 = client.post(
            "/api/v1/backtests",
            headers=owner_headers,
            json={
                "dataset_id": ds_a,
                "name": "Corrupt Snap",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "snapshot_id": snap_corrupt_id,
            },
        )
        assert res_409.status_code == 409
        detail_409 = res_409.json()["detail"]
        assert "Digest mismatch in snapshot" in detail_409
        assert "9999.0" not in detail_409
        assert snap_a_sha not in detail_409

        # 5. Unrelated ValueError validation remains HTTP 422
        res_bad_dates = client.post(
            "/api/v1/backtests",
            headers=owner_headers,
            json={
                "dataset_id": ds_a,
                "name": "Bad Dates",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "start_date": "2025-12-31",
                "end_date": "2025-01-01",
            },
        )
        assert res_bad_dates.status_code == 422

        # 6. Valid snapshot-backed backtest succeeds -> HTTP 201
        res_201 = client.post(
            "/api/v1/backtests",
            headers=owner_headers,
            json={
                "dataset_id": ds_a,
                "name": "Valid Snapshot BT",
                "strategy_type": "equal_weight",
                "assets": ["AAPL:US", "MSFT:US"],
                "snapshot_id": snap_a_id,
            },
        )
        assert res_201.status_code == 201
        assert res_201.json()["snapshot_id"] == snap_a_id

        # 7. Fallback SnapshotError subclass maps safely to HTTP 400
        fallback_http = snapshot_error_to_http_exception(SnapshotError("internal detail"))
        assert fallback_http.status_code == 400
        assert "internal detail" not in str(fallback_http.detail)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)
