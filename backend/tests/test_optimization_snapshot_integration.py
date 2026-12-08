"""Regression tests for Phase 8.2.2B.2: Optimization Snapshot Integration."""

from __future__ import annotations

from datetime import date
import json
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import pytest

from app.auth.security import create_access_token, hash_password
from app.db.models import (
    AssetModel,
    DatasetModel,
    DatasetSnapshotModel,
    OptimizationRunModel,
    PriceBarModel,
    UserModel,
)
from app.db.session import get_db_session
from app.main import app
from app.market_data.snapshot_service import create_dataset_snapshot


def _seed_opt_user(session) -> UserModel:
    uid = str(uuid.uuid4())
    user = UserModel(
        id=uid,
        email=f"opt_snap_{uid[:8]}@qpe.io",
        hashed_password=hash_password("StrongPass123!"),
        full_name="Optimization Snapshot User",
        role="researcher",
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _seed_opt_dataset(session, owner_id: str) -> str:
    ds_id = str(uuid.uuid4())
    ds = DatasetModel(
        id=ds_id,
        user_id=owner_id,
        is_shared=False,
        filename=f"{ds_id[:8]}.csv",
        source_type="csv_upload",
        content_sha256="b" * 64,
        rows_examined=12,
        valid_rows=12,
        rejected_rows=0,
        status="completed",
    )
    session.add(ds)
    session.flush()

    prices_by_ticker = {
        "AAPL": [100.0, 102.0, 101.0, 104.0, 106.0, 108.0],
        "MSFT": [200.0, 201.0, 204.0, 203.0, 206.0, 209.0],
    }
    dates = [
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
        date(2025, 1, 9),
    ]
    for ticker, series in prices_by_ticker.items():
        aid = f"{ticker}:US"
        session.add(
            AssetModel(
                dataset_id=ds_id,
                asset_id=aid,
                ticker=ticker,
                market="US",
                currency="USD",
                start_date=dates[0],
                end_date=dates[-1],
                observation_count=len(dates),
            )
        )
        for dt, px in zip(dates, series):
            session.add(
                PriceBarModel(
                    dataset_id=ds_id,
                    asset_id=aid,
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
    session.flush()
    return ds_id


def test_optimization_snapshot_execution_equivalence_immutability_and_persistence() -> None:
    with get_db_session() as session:
        owner = _seed_opt_user(session)
        ds_id = _seed_opt_dataset(session, owner.id)
        snap = create_dataset_snapshot(ds_id, owner, session, tag="opt-v1")
        session.commit()
        owner_id = owner.id
        owner_role = owner.role
        snap_id = snap.id
        snap_sha = snap.manifest_sha256

    headers = {"Authorization": f"Bearer {create_access_token(owner_id, {'role': owner_role})}"}
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    client = TestClient(app)
    try:
        for objective in ("min_variance", "max_sharpe", "equal_weight"):
            base_req = {
                "portfolio": {
                    "name": f"Opt {objective}",
                    "dataset_id": ds_id,
                    "assets": ["AAPL:US", "MSFT:US"],
                    "constraints": {
                        "default_min_weight": 0.1,
                        "default_max_weight": 0.9,
                        "target_total_weight": 1.0,
                        "allow_short": False,
                    },
                },
                "objective": objective,
                "risk_free_rate": 0.02,
                "annualized": True,
                "periods_per_year": 252,
            }
            # Operational baseline (legacy no-snapshot path)
            res_op = client.post(
                "/api/v1/optimization-runs",
                headers=headers,
                json={"optimization_request": base_req},
            )
            assert res_op.status_code == 201
            op_data = res_op.json()
            assert op_data["snapshot_id"] is None

            # Snapshot-backed run must not call get_dataset_rows (in service or optimization_service) and must match mathematically
            with (
                patch("app.portfolio.optimization_service.get_dataset_rows") as mock_rows,
                patch("app.portfolio.service.get_dataset_rows") as mock_val_rows,
                patch("app.portfolio.service.get_dataset_assets") as mock_val_assets,
            ):
                res_snap = client.post(
                    "/api/v1/optimization-runs",
                    headers=headers,
                    json={"optimization_request": base_req, "snapshot_id": snap_id},
                )
                mock_rows.assert_not_called()
                mock_val_rows.assert_not_called()
                mock_val_assets.assert_not_called()

            assert res_snap.status_code == 201
            snap_data = res_snap.json()
            assert snap_data["snapshot_id"] == snap_id
            assert snap_data["reproducibility"]["snapshot_id"] == snap_id
            assert snap_data["reproducibility"]["manifest_sha256"] == snap_sha
            assert snap_data["reproducibility"]["verified_replay"] is True
            assert snap_data["weights"] == pytest.approx(op_data["weights"], abs=1e-6)
            assert snap_data["expected_return"] == pytest.approx(op_data["expected_return"], abs=1e-6)
            assert snap_data["expected_volatility"] == pytest.approx(op_data["expected_volatility"], abs=1e-6)
            if objective == "min_variance":
                min_var_weights = snap_data["weights"]

            # Verify saved run retrieval retains snapshot_id & reproducibility metadata
            res_get = client.get(f"/api/v1/optimization-runs/{snap_data['id']}", headers=headers)
            assert res_get.status_code == 200
            assert res_get.json()["snapshot_id"] == snap_id
            assert res_get.json()["reproducibility"]["manifest_sha256"] == snap_sha

        # Mutate underlying operational PriceBarModel rows -> snapshot-backed optimization remains immutable
        with get_db_session() as session:
            bars = session.query(PriceBarModel).filter_by(dataset_id=ds_id, ticker="AAPL").all()
            for bar in bars:
                bar.close = 1.0
            session.commit()

        res_replayed = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={
                "optimization_request": {
                    "portfolio": {
                        "name": "Replay After Mutation",
                        "dataset_id": ds_id,
                        "assets": ["AAPL:US", "MSFT:US"],
                        "constraints": {
                            "default_min_weight": 0.1,
                            "default_max_weight": 0.9,
                            "target_total_weight": 1.0,
                            "allow_short": False,
                        },
                    },
                    "objective": "min_variance",
                    "risk_free_rate": 0.02,
                    "annualized": True,
                    "periods_per_year": 252,
                },
                "snapshot_id": snap_id,
            },
        )
        assert res_replayed.status_code == 201
        assert res_replayed.json()["snapshot_id"] == snap_id
        assert res_replayed.json()["weights"] == pytest.approx(min_var_weights, abs=1e-6)

        # Verify list endpoint returns both legacy (None) and snapshot-bound runs
        res_list = client.get(f"/api/v1/optimization-runs?dataset_id={ds_id}", headers=headers)
        assert res_list.status_code == 200
        runs = res_list.json()
        assert any(r["snapshot_id"] is None for r in runs)
        assert any(r["snapshot_id"] == snap_id for r in runs)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)


def test_optimization_snapshot_failures_fail_closed_without_fallback() -> None:
    with get_db_session() as session:
        owner = _seed_opt_user(session)
        attacker = _seed_opt_user(session)
        ds_a = _seed_opt_dataset(session, owner.id)
        ds_b = _seed_opt_dataset(session, owner.id)
        attacker_ds = _seed_opt_dataset(session, attacker.id)

        snap_a = create_dataset_snapshot(ds_a, owner, session, tag="sec-a")
        snap_b = create_dataset_snapshot(ds_b, owner, session, tag="sec-b")
        snap_corrupt = create_dataset_snapshot(ds_a, owner, session, tag="sec-corrupt")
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

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner_id, {'role': owner_role})}"}
    attacker_headers = {"Authorization": f"Bearer {create_access_token(attacker_id, {'role': attacker_role})}"}
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    client = TestClient(app)
    try:
        def _payload(dataset_id: str, snapshot_id: str) -> dict:
            return {
                "optimization_request": {
                    "portfolio": {
                        "name": "Fail Closed Test",
                        "dataset_id": dataset_id,
                        "assets": ["AAPL:US", "MSFT:US"],
                    },
                    "objective": "min_variance",
                },
                "snapshot_id": snapshot_id,
            }

        with (
            patch("app.portfolio.optimization_service.get_dataset_rows") as mock_rows,
            patch("app.portfolio.service.get_dataset_rows") as mock_val_rows,
        ):
            # Missing snapshot -> 404
            r404 = client.post("/api/v1/optimization-runs", headers=owner_headers, json=_payload(ds_a, "no-such-snap"))
            assert r404.status_code == 404

            # Unauthorized private snapshot -> 403
            r403 = client.post("/api/v1/optimization-runs", headers=attacker_headers, json=_payload(attacker_ds, snap_a_id))
            assert r403.status_code == 403

            # Cross-dataset snapshot mismatch -> 422
            r422 = client.post("/api/v1/optimization-runs", headers=owner_headers, json=_payload(ds_a, snap_b_id))
            assert r422.status_code == 422

            # Corrupted snapshot integrity -> 409
            r409 = client.post("/api/v1/optimization-runs", headers=owner_headers, json=_payload(ds_a, snap_corrupt_id))
            assert r409.status_code == 409

            mock_rows.assert_not_called()
            mock_val_rows.assert_not_called()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)


def test_snapshot_optimization_independent_of_deleted_operational_rows_and_preserves_validation() -> None:
    with get_db_session() as session:
        owner = _seed_opt_user(session)
        ds_id = _seed_opt_dataset(session, owner.id)
        snap = create_dataset_snapshot(ds_id, owner, session, tag="indep-v1")
        session.commit()
        owner_id = owner.id
        owner_role = owner.role
        snap_id = snap.id

    headers = {"Authorization": f"Bearer {create_access_token(owner_id, {'role': owner_role})}"}
    saved_overrides = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    client = TestClient(app)
    try:
        base_req = {
            "portfolio": {
                "name": "Independence Opt",
                "dataset_id": ds_id,
                "assets": ["AAPL:US", "MSFT:US"],
                "constraints": {
                    "default_min_weight": 0.1,
                    "default_max_weight": 0.9,
                    "target_total_weight": 1.0,
                    "allow_short": False,
                },
            },
            "objective": "min_variance",
            "risk_free_rate": 0.02,
            "annualized": True,
            "periods_per_year": 252,
        }

        baseline_res = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={"optimization_request": base_req, "snapshot_id": snap_id},
        )
        assert baseline_res.status_code == 201
        baseline_weights = baseline_res.json()["weights"]

        # 1. Delete all operational PriceBarModel rows -> snapshot-backed run still succeeds
        with get_db_session() as session:
            session.query(PriceBarModel).filter_by(dataset_id=ds_id).delete()
            session.commit()

        with (
            patch("app.portfolio.service.get_dataset_rows") as mock_val_rows,
            patch("app.portfolio.service.get_dataset_assets") as mock_val_assets,
        ):
            no_bars_res = client.post(
                "/api/v1/optimization-runs",
                headers=headers,
                json={"optimization_request": base_req, "snapshot_id": snap_id},
            )
            mock_val_rows.assert_not_called()
            mock_val_assets.assert_not_called()
        assert no_bars_res.status_code == 201
        assert no_bars_res.json()["weights"] == pytest.approx(baseline_weights, abs=1e-6)

        # 2. Delete all operational AssetModel rows -> snapshot-backed run still succeeds
        with get_db_session() as session:
            session.query(AssetModel).filter_by(dataset_id=ds_id).delete()
            session.commit()

        no_assets_res = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={"optimization_request": base_req, "snapshot_id": snap_id},
        )
        assert no_assets_res.status_code == 201
        assert no_assets_res.json()["weights"] == pytest.approx(baseline_weights, abs=1e-6)

        # 3. Invalid portfolio constraints still fail validation in snapshot mode
        infeasible_req = {
            "portfolio": {
                "name": "Infeasible Snapshot Opt",
                "dataset_id": ds_id,
                "assets": ["AAPL:US", "MSFT:US"],
                "constraints": {
                    "default_min_weight": 0.7,
                    "default_max_weight": 0.9,
                    "target_total_weight": 1.0,
                    "allow_short": False,
                },
            },
            "objective": "min_variance",
        }
        infeasible_res = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={"optimization_request": infeasible_req, "snapshot_id": snap_id},
        )
        assert infeasible_res.status_code == 201
        assert infeasible_res.json()["status"] == "failed"

        # 4. Asset mismatch against snapshot universe is rejected (422 from resolver)
        mismatch_req = {
            "portfolio": {
                "name": "Mismatch Asset Opt",
                "dataset_id": ds_id,
                "assets": ["AAPL:US", "TSLA:US"],
            },
            "objective": "min_variance",
        }
        mismatch_res = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={"optimization_request": mismatch_req, "snapshot_id": snap_id},
        )
        assert mismatch_res.status_code == 422

        # 5. Legacy non-snapshot optimization still fails operational validation when operational rows are missing
        legacy_res = client.post(
            "/api/v1/optimization-runs",
            headers=headers,
            json={"optimization_request": base_req},
        )
        assert legacy_res.status_code == 201
        assert legacy_res.json()["status"] == "failed"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved_overrides)
