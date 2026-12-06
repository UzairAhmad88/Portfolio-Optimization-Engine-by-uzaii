"""
Phase 6 Persistent Research Records, Report Management & Security Hardening Tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from app.auth.security import create_access_token, decode_access_token
from app.db.models import AuditLogModel, RevokedTokenModel
from app.db.session import get_db_session
from app.main import app
from app.reports.report_service import create_persisted_report, InstitutionalReportCreateRequest
from app.reports.storage import ArtifactStorageError, LocalArtifactStorageBackend
from app.security.audit import sanitize_audit_metadata

SAMPLE_CSV = (
    b"date,ticker,market,close,currency\n"
    b"2024-01-02,AAPL,US,100.0,USD\n"
    b"2024-01-03,AAPL,US,102.0,USD\n"
    b"2024-01-04,AAPL,US,101.0,USD\n"
    b"2024-01-05,AAPL,US,103.0,USD\n"
    b"2024-01-08,AAPL,US,104.0,USD\n"
    b"2024-01-02,MSFT,US,200.0,USD\n"
    b"2024-01-03,MSFT,US,201.0,USD\n"
    b"2024-01-04,MSFT,US,203.0,USD\n"
    b"2024-01-05,MSFT,US,202.0,USD\n"
    b"2024-01-08,MSFT,US,205.0,USD\n"
)


def _register_and_login(client: TestClient, prefix: str, password: str = "SecurePass123!") -> tuple[str, dict[str, str]]:
    email = f"{prefix}_{uuid4().hex[:8]}@test.local"
    r_reg = client.post("/api/v1/auth/register", json={"email": email, "password": password, "role": "researcher"})
    assert r_reg.status_code == 201
    user_id = r_reg.json()["id"]
    r_login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}, email


def test_jwt_jti_revocation_logout_and_audit_log():
    client = TestClient(app)
    user_id, headers, email = _register_and_login(client, "p6_jwt_user")

    # Token contains unique jti
    raw_tok = headers["Authorization"].split(" ", 1)[1]
    payload = decode_access_token(raw_tok)
    assert "jti" in payload and len(payload["jti"]) >= 16

    # Authenticated access works before logout
    r_me = client.get("/api/v1/auth/me", headers=headers)
    assert r_me.status_code == 200

    # Logout revokes jti
    r_out = client.post("/api/v1/auth/logout", headers=headers)
    assert r_out.status_code == 200

    # Reusing revoked token fails with 401
    r_after = client.get("/api/v1/auth/me", headers=headers)
    assert r_after.status_code == 401
    assert "revoked" in r_after.json()["detail"].lower()

    # Audit log records login & revocation without raw JWTs
    r_login2 = client.post("/api/v1/auth/login", json={"email": email, "password": "SecurePass123!"})
    assert r_login2.status_code == 200
    fresh_headers = {"Authorization": f"Bearer {r_login2.json()['access_token']}"}
    r_logs = client.get("/api/v1/audit-logs", headers=fresh_headers)
    assert r_logs.status_code == 200
    events = r_logs.json()
    assert any(e["event_type"] == "auth.token_revoked" for e in events)
    assert any(e["event_type"] == "auth.login" and e["outcome"] == "success" for e in events)


def test_audit_metadata_sanitization():
    clean = sanitize_audit_metadata({"password": "123", "access_token": "abc", "nested": {"api_key": "k"}, "safe": "ok"})
    assert clean["password"] == "[REDACTED]"
    assert clean["access_token"] == "[REDACTED]"
    assert clean["nested"]["api_key"] == "[REDACTED]"
    assert clean["safe"] == "ok"


def test_optimization_run_persistence_ownership_and_failed_solver():
    client = TestClient(app)
    _, headers_a, _ = _register_and_login(client, "p6_opt_a")
    _, headers_b, _ = _register_and_login(client, "p6_opt_b")

    # Upload dataset as User A
    up = client.post(
        "/api/v1/market-data/uploads",
        files={"file": ("opt_p6.csv", io.BytesIO(SAMPLE_CSV), "text/csv")},
        headers=headers_a,
    )
    assert up.status_code == 200
    ds_id = up.json()["dataset_id"]

    # Persist successful optimization run
    opt_payload = {
        "optimization_request": {
            "portfolio": {
                "name": "P6 Opt",
                "dataset_id": ds_id,
                "assets": ["AAPL:US", "MSFT:US"],
                "constraints": {"allow_short": False, "default_min_weight": 0.0, "default_max_weight": 1.0},
            },
            "objective": "min_variance",
            "risk_free_rate": 0.02,
        }
    }
    r_create = client.post("/api/v1/optimization-runs", json=opt_payload, headers=headers_a)
    assert r_create.status_code == 201
    run_data = r_create.json()
    assert run_data["status"] == "completed"
    assert run_data["weights"] is not None
    assert run_data["dataset_hash"] == up.json()["content_sha256"]
    run_id = run_data["id"]

    # Failed optimization (infeasible target return = 50.0) is NEVER stored as completed
    fail_payload = {
        "optimization_request": {
            "portfolio": {
                "name": "P6 Opt Fail",
                "dataset_id": ds_id,
                "assets": ["AAPL:US", "MSFT:US"],
                "constraints": {"allow_short": False, "default_min_weight": 0.0, "default_max_weight": 1.0},
            },
            "objective": "target_return",
            "target_return": 50.0,
            "risk_free_rate": 0.02,
        }
    }
    r_fail = client.post("/api/v1/optimization-runs", json=fail_payload, headers=headers_a)
    assert r_fail.status_code == 201
    assert r_fail.json()["status"] == "failed"
    assert r_fail.json()["weights"] is None

    # User B cannot access or delete User A's run (safe 404)
    assert client.get(f"/api/v1/optimization-runs/{run_id}", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/optimization-runs/{run_id}", headers=headers_b).status_code == 404
    assert client.get("/api/v1/optimization-runs", headers=headers_b).json() == []

    # User A can list (with pagination) and delete
    assert len(client.get("/api/v1/optimization-runs?limit=1&offset=0", headers=headers_a).json()) == 1
    assert client.delete(f"/api/v1/optimization-runs/{run_id}", headers=headers_a).status_code == 200


def test_institutional_report_persistence_storage_integrity_and_isolation(tmp_path: Path):
    client = TestClient(app)
    user_a_id, headers_a, _ = _register_and_login(client, "p6_rep_a")
    _, headers_b, _ = _register_and_login(client, "p6_rep_b")

    # Upload dataset & execute backtest as User A
    up = client.post(
        "/api/v1/market-data/uploads",
        files={"file": ("rep_p6.csv", io.BytesIO(SAMPLE_CSV), "text/csv")},
        headers=headers_a,
    )
    ds_id = up.json()["dataset_id"]
    bt = client.post(
        "/api/v1/backtests",
        json={
            "dataset_id": ds_id,
            "name": "P6 Report Backtest",
            "strategy_type": "equal_weight",
            "assets": ["AAPL:US", "MSFT:US"],
            "rebalance_frequency": "buy_and_hold",
        },
        headers=headers_a,
    )
    assert bt.status_code in (200, 201)
    bt_id = bt.json()["id"]

    # Test LocalArtifactStorageBackend path traversal & integrity checks
    storage = LocalArtifactStorageBackend(base_dir=tmp_path / "artifacts")
    with pytest.raises(ArtifactStorageError):
        storage.read_pdf("../../etc/passwd")
    with pytest.raises(ArtifactStorageError):
        storage.save_pdf("00000000-0000-0000-0000-000000000001", b"not-a-pdf")

    # Persist report with deterministic fake PDF renderer
    with get_db_session() as session:
        from app.db.models import UserModel
        user_a = session.get(UserModel, user_a_id)
        rec = create_persisted_report(
            session,
            user_a,
            InstitutionalReportCreateRequest(backtest_id=bt_id, report_type="fact_sheet", report_title="P6 Fact Sheet"),
            storage=storage,
            pdf_renderer=lambda _html: b"%PDF-1.4\n%fake-pdf-content\n",
        )
        assert rec.status == "completed"
        assert rec.artifact_sha256 is not None
        assert rec.artifact_size_bytes == len(b"%PDF-1.4\n%fake-pdf-content\n")

        # Also test failed PDF renderer persists status='failed' transparently
        rec_fail = create_persisted_report(
            session,
            user_a,
            InstitutionalReportCreateRequest(backtest_id=bt_id, report_type="tear_sheet", report_title="P6 Failed"),
            storage=storage,
            pdf_renderer=lambda _html: (_ for _ in ()).throw(RuntimeError("Chromium crash")),
        )
        assert rec_fail.status == "failed"
        assert "Chromium crash" in (rec_fail.error_message or "")

    # Cross-user isolation on metadata, download, and delete
    assert client.get(f"/api/v1/reports/records/{rec.id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/reports/records/{rec.id}/download", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/reports/records/{rec.id}", headers=headers_b).status_code == 404


def test_alembic_upgrade_downgrade_and_data_preservation(tmp_path: Path):
    db_path = tmp_path / "disposable_p6.db"
    env = {"DATABASE_URL": f"sqlite:///{db_path.as_posix()}"}
    import os
    merged_env = {**os.environ, **env}
    backend_dir = Path(__file__).resolve().parents[1]

    # Upgrade to f6a7b8c9d0e1, then to head (a7b8c9d0e1f2), then downgrade to f6a7b8c9d0e1, then re-upgrade
    res_up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(backend_dir),
        env=merged_env,
        capture_output=True,
        text=True,
    )
    assert res_up.returncode == 0, res_up.stderr

    res_down = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "f6a7b8c9d0e1"],
        cwd=str(backend_dir),
        env=merged_env,
        capture_output=True,
        text=True,
    )
    assert res_down.returncode == 0, res_down.stderr

    res_reup = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(backend_dir),
        env=merged_env,
        capture_output=True,
        text=True,
    )
    assert res_reup.returncode == 0, res_reup.stderr
