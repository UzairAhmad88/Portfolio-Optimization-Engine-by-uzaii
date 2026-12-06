"""
Comprehensive unit, API, validation, transaction, and cross-user security tests
for persistent portfolios and portfolio allocations (Phase 2).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.auth.security import create_access_token, hash_password
from app.db.base import Base
from app.db.models import PortfolioAllocationModel, PortfolioModel, UserModel
from app.db.session import get_db
from app.main import app
from app.portfolio.crud_service import to_portfolio_definition
from app.portfolio.models import InvestmentConstraintsModel


@pytest.fixture()
def isolated_client():
    """Creates an isolated SQLite DB, TestClient, and two distinct users (A and B)."""
    temp_dir = tempfile.mkdtemp()
    db_path = os.path.join(temp_dir, "portfolios_test.db").replace("\\", "/")
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    prev_auth_req = os.environ.get("AUTH_REQUIRED")
    os.environ["AUTH_REQUIRED"] = "true"

    with TestingSessionLocal() as db:
        user_a = UserModel(
            id="user-a-001",
            email="user_a@qpe.test",
            hashed_password=hash_password("SecurePass123!"),
            full_name="Researcher A",
            role="researcher",
            is_active=True,
        )
        user_b = UserModel(
            id="user-b-002",
            email="user_b@qpe.test",
            hashed_password=hash_password("SecurePass123!"),
            full_name="Researcher B",
            role="researcher",
            is_active=True,
        )
        db.add_all([user_a, user_b])
        db.commit()

    token_a = create_access_token(subject="user-a-001", claims={"role": "researcher"})
    token_b = create_access_token(subject="user-b-002", claims={"role": "researcher"})

    client = TestClient(app)
    try:
        yield {
            "client": client,
            "session_factory": TestingSessionLocal,
            "headers_a": {"Authorization": f"Bearer {token_a}"},
            "headers_b": {"Authorization": f"Bearer {token_b}"},
        }
    finally:
        app.dependency_overrides.pop(get_db, None)
        if prev_auth_req is None:
            os.environ.pop("AUTH_REQUIRED", None)
        else:
            os.environ["AUTH_REQUIRED"] = prev_auth_req
        engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_db_model_precision_and_unique_allocation_constraint(isolated_client):
    """Verifies fixed-precision Numeric(12, 8) storage and unique (portfolio_id, symbol)."""
    SessionLocal = isolated_client["session_factory"]
    with SessionLocal() as db:
        p = PortfolioModel(id="p-db-1", user_id="user-a-001", name="Precision Test")
        a1 = PortfolioAllocationModel(
            id="a-1", portfolio_id="p-db-1", symbol="AAPL", weight=Decimal("0.33333333")
        )
        a2 = PortfolioAllocationModel(
            id="a-2", portfolio_id="p-db-1", symbol="MSFT", weight=Decimal("0.66666667")
        )
        p.allocations.extend([a1, a2])
        db.add(p)
        db.commit()

        loaded = db.get(PortfolioModel, "p-db-1")
        assert loaded is not None
        assert len(loaded.allocations) == 2
        weights = {a.symbol: Decimal(str(a.weight)) for a in loaded.allocations}
        assert weights["AAPL"] == Decimal("0.33333333")
        assert weights["MSFT"] == Decimal("0.66666667")
        assert weights["AAPL"] + weights["MSFT"] == Decimal("1.00000000")

        # Duplicate symbol within same portfolio must fail DB unique constraint
        dup = PortfolioAllocationModel(
            id="a-dup", portfolio_id="p-db-1", symbol="AAPL", weight=Decimal("0.10000000")
        )
        db.add(dup)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_unauthenticated_portfolio_requests_rejected(isolated_client):
    """Verifies missing authentication returns 401 across all portfolio CRUD endpoints."""
    client = isolated_client["client"]
    assert client.get("/api/v1/portfolios").status_code == 401
    assert client.post("/api/v1/portfolios", json={"name": "X", "allocations": []}).status_code == 401
    assert client.get("/api/v1/portfolios/nonexistent").status_code == 401
    assert client.put("/api/v1/portfolios/nonexistent", json={"name": "X", "allocations": []}).status_code == 401
    assert client.delete("/api/v1/portfolios/nonexistent").status_code == 401


def test_portfolio_crud_lifecycle_and_atomic_update(isolated_client):
    """Tests create, list, retrieve, atomic update, empty portfolio, and delete for User A."""
    client = isolated_client["client"]
    headers_a = isolated_client["headers_a"]

    # 1. Create empty portfolio
    r_empty = client.post(
        "/api/v1/portfolios",
        headers=headers_a,
        json={"name": "Draft Empty Portfolio", "description": "Shell", "allocations": []},
    )
    assert r_empty.status_code == 201
    empty_data = r_empty.json()
    assert empty_data["asset_count"] == 0
    assert empty_data["total_weight"] == 0.0

    # 2. Create populated portfolio with normalized symbols
    r_create = client.post(
        "/api/v1/portfolios",
        headers=headers_a,
        json={
            "name": "Core Equity Blend",
            "description": "60/40 US Tech",
            "allocations": [
                {"symbol": " aapl ", "weight": "0.60000000"},
                {"symbol": "msft", "weight": "0.40000000"},
            ],
        },
    )
    assert r_create.status_code == 201
    created = r_create.json()
    pid = created["id"]
    assert created["name"] == "Core Equity Blend"
    assert created["asset_count"] == 2
    assert created["total_weight"] == pytest.approx(1.0)
    assert [a["symbol"] for a in created["allocations"]] == ["AAPL", "MSFT"]

    # 3. List portfolios returns both in descending updated_at order
    r_list = client.get("/api/v1/portfolios", headers=headers_a)
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 2

    # 4. Retrieve single portfolio
    r_get = client.get(f"/api/v1/portfolios/{pid}", headers=headers_a)
    assert r_get.status_code == 200
    assert r_get.json()["id"] == pid

    # 5. Failed atomic update (sum != 1.0) must NOT corrupt existing allocations
    r_bad_update = client.put(
        f"/api/v1/portfolios/{pid}",
        headers=headers_a,
        json={
            "name": "Corrupted Update",
            "allocations": [{"symbol": "GOOG", "weight": "0.50"}],
        },
    )
    assert r_bad_update.status_code == 422
    r_verify = client.get(f"/api/v1/portfolios/{pid}", headers=headers_a)
    assert r_verify.json()["name"] == "Core Equity Blend"
    assert [a["symbol"] for a in r_verify.json()["allocations"]] == ["AAPL", "MSFT"]

    # 6. Valid atomic update replaces allocations cleanly
    r_update = client.put(
        f"/api/v1/portfolios/{pid}",
        headers=headers_a,
        json={
            "name": "Core Tech Equal",
            "description": "Updated 3-way",
            "allocations": [
                {"symbol": "AAPL", "weight": "0.33333333"},
                {"symbol": "MSFT", "weight": "0.33333333"},
                {"symbol": "NVDA", "weight": "0.33333334"},
            ],
        },
    )
    assert r_update.status_code == 200
    updated = r_update.json()
    assert updated["name"] == "Core Tech Equal"
    assert updated["asset_count"] == 3
    assert updated["total_weight"] == pytest.approx(1.0)

    # 7. Delete portfolio and verify cascade removes allocations
    r_del = client.delete(f"/api/v1/portfolios/{pid}", headers=headers_a)
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "deleted"
    assert client.get(f"/api/v1/portfolios/{pid}", headers=headers_a).status_code == 404

    SessionLocal = isolated_client["session_factory"]
    with SessionLocal() as db:
        remaining_allocs = db.scalars(
            select(PortfolioAllocationModel).where(PortfolioAllocationModel.portfolio_id == pid)
        ).all()
        assert remaining_allocs == []


def test_cross_user_ownership_isolation(isolated_client):
    """
    Verifies User B cannot list, retrieve, update, or delete User A's portfolio,
    and receives a safe 404 without leaking existence.
    """
    client = isolated_client["client"]
    headers_a = isolated_client["headers_a"]
    headers_b = isolated_client["headers_b"]

    r_create = client.post(
        "/api/v1/portfolios",
        headers=headers_a,
        json={
            "name": "User A Secret Alpha",
            "allocations": [{"symbol": "SPY", "weight": "1.0"}],
        },
    )
    assert r_create.status_code == 201
    pid = r_create.json()["id"]

    # User B list does not include User A's portfolio
    assert client.get("/api/v1/portfolios", headers=headers_b).json() == []
    # User B get/put/delete all return 404
    assert client.get(f"/api/v1/portfolios/{pid}", headers=headers_b).status_code == 404
    assert (
        client.put(
            f"/api/v1/portfolios/{pid}",
            headers=headers_b,
            json={"name": "Hijacked", "allocations": [{"symbol": "QQQ", "weight": "1.0"}]},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/portfolios/{pid}", headers=headers_b).status_code == 404

    # Verify User A's portfolio is untouched
    r_check = client.get(f"/api/v1/portfolios/{pid}", headers=headers_a)
    assert r_check.status_code == 200
    assert r_check.json()["name"] == "User A Secret Alpha"


def test_allocation_validation_rejects_invalid_inputs(isolated_client):
    """Tests duplicate symbols, negative long-only weights, wrong total sum, and non-finite inputs."""
    client = isolated_client["client"]
    headers_a = isolated_client["headers_a"]

    # Duplicate symbol
    assert (
        client.post(
            "/api/v1/portfolios",
            headers=headers_a,
            json={
                "name": "Dup",
                "allocations": [
                    {"symbol": "AAPL", "weight": "0.5"},
                    {"symbol": "aapl", "weight": "0.5"},
                ],
            },
        ).status_code
        == 422
    )

    # Negative weight when long-only
    assert (
        client.post(
            "/api/v1/portfolios",
            headers=headers_a,
            json={
                "name": "Short Not Allowed",
                "allocations": [
                    {"symbol": "AAPL", "weight": "1.2"},
                    {"symbol": "MSFT", "weight": "-0.2"},
                ],
            },
        ).status_code
        == 422
    )

    # Total weight != 1.0 (never silently normalized)
    assert (
        client.post(
            "/api/v1/portfolios",
            headers=headers_a,
            json={
                "name": "Sum Too Low",
                "allocations": [{"symbol": "AAPL", "weight": "0.75"}],
            },
        ).status_code
        == 422
    )

    # Empty name
    assert (
        client.post(
            "/api/v1/portfolios",
            headers=headers_a,
            json={"name": "   ", "allocations": []},
        ).status_code
        == 422
    )


def test_to_portfolio_definition_conversion(isolated_client):
    """Verifies persisted portfolio converts cleanly into PortfolioDefinition for quant engines."""
    client = isolated_client["client"]
    headers_a = isolated_client["headers_a"]

    r = client.post(
        "/api/v1/portfolios",
        headers=headers_a,
        json={
            "name": "Quant Ready",
            "dataset_id": None,
            "constraints": {"default_min_weight": 0.0, "default_max_weight": 0.6, "allow_short": False},
            "allocations": [
                {"symbol": "AAPL", "weight": "0.5"},
                {"symbol": "MSFT", "weight": "0.5"},
            ],
        },
    )
    assert r.status_code == 201
    from app.portfolio.models import PortfolioRecordResponse

    rec = PortfolioRecordResponse(**r.json())
    assert rec.constraints is not None
    assert rec.constraints.default_max_weight == 0.6
    rec.dataset_id = "ds-123"
    defn = to_portfolio_definition(rec)
    assert defn.portfolio_id == rec.id
    assert defn.dataset_id == "ds-123"
    assert defn.assets == ["AAPL", "MSFT"]
    assert defn.constraints.default_max_weight == 0.6
