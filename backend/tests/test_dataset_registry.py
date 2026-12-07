import concurrent.futures
from datetime import date

import pytest

from app.market_data.service import (
    DatasetNotFoundError,
    clear_dataset_registry,
    get_dataset_metadata,
    get_dataset_registry_capacity,
    get_dataset_registry_size,
    is_dataset_cached,
    query_dataset,
    register_csv_dataset,
    set_dataset_registry_capacity,
)

SAMPLE_CSV_A = b"date,ticker,market,close,currency\n2025-01-02,AAPL,US,100,USD\n"

SAMPLE_CSV_B = b"date,ticker,market,close,currency\n2025-01-02,MSFT,US,200,USD\n"

SAMPLE_CSV_C = b"date,ticker,market,close,currency\n2025-01-02,GOOG,US,300,USD\n"


@pytest.fixture(autouse=True)
def clean_registry():
    clear_dataset_registry()
    set_dataset_registry_capacity(30)
    yield
    clear_dataset_registry()
    set_dataset_registry_capacity(30)


def test_registry_default_capacity():
    assert get_dataset_registry_capacity() == 30
    assert get_dataset_registry_size() == 0


def test_registry_capacity_limit_and_lru_eviction():
    set_dataset_registry_capacity(2)
    assert get_dataset_registry_capacity() == 2

    meta1 = register_csv_dataset(SAMPLE_CSV_A, "a.csv")
    id1 = meta1["dataset_id"]
    assert get_dataset_registry_size() == 1

    meta2 = register_csv_dataset(SAMPLE_CSV_B, "b.csv")
    id2 = meta2["dataset_id"]
    assert get_dataset_registry_size() == 2

    # Registering third dataset must evict oldest (id1) from memory ONLY
    meta3 = register_csv_dataset(SAMPLE_CSV_C, "c.csv")
    id3 = meta3["dataset_id"]
    assert get_dataset_registry_size() == 2

    # id1 should now be evicted from memory, but STILL persisted in DB and reloadable!
    assert not is_dataset_cached(id1)
    assert is_dataset_cached(id2)
    assert is_dataset_cached(id3)

    reloaded1 = get_dataset_metadata(id1)
    assert reloaded1["filename"] == "a.csv"
    assert is_dataset_cached(id1)


def test_registry_access_refreshes_recency():
    set_dataset_registry_capacity(2)

    meta1 = register_csv_dataset(SAMPLE_CSV_A, "a.csv")
    id1 = meta1["dataset_id"]

    meta2 = register_csv_dataset(SAMPLE_CSV_B, "b.csv")
    id2 = meta2["dataset_id"]

    # Accessing id1 refreshes its recency (making id2 the least recently used)
    get_dataset_metadata(id1)

    # Adding third dataset must now evict id2 from memory, NOT id1!
    meta3 = register_csv_dataset(SAMPLE_CSV_C, "c.csv")
    id3 = meta3["dataset_id"]

    # id2 was evicted from memory, id1 and id3 are retained in memory
    assert not is_dataset_cached(id2)
    assert is_dataset_cached(id1)
    assert is_dataset_cached(id3)

    # id2 is still persisted in DB and reloadable
    assert get_dataset_metadata(id2)["filename"] == "b.csv"


def test_query_dataset_refreshes_recency():
    set_dataset_registry_capacity(2)

    meta1 = register_csv_dataset(SAMPLE_CSV_A, "a.csv")
    id1 = meta1["dataset_id"]

    meta2 = register_csv_dataset(SAMPLE_CSV_B, "b.csv")
    id2 = meta2["dataset_id"]

    # Querying id1 refreshes its recency
    res = query_dataset(id1, start_date=date(2025, 1, 1), end_date=date(2025, 1, 5))
    assert res["row_count"] == 1

    # Adding third dataset evicts id2 from memory
    meta3 = register_csv_dataset(SAMPLE_CSV_C, "c.csv")
    id3 = meta3["dataset_id"]

    assert not is_dataset_cached(id2)
    assert is_dataset_cached(id1)
    assert is_dataset_cached(id3)

    # Querying id2 reloads from DB without raising DatasetNotFoundError
    res2 = query_dataset(id2, start_date=date(2025, 1, 1), end_date=date(2025, 1, 5))
    assert res2["row_count"] == 1


def test_unknown_dataset_id_raises_not_found():
    with pytest.raises(DatasetNotFoundError, match="was not found"):
        get_dataset_metadata("non-existent-uuid")

    with pytest.raises(DatasetNotFoundError, match="was not found"):
        query_dataset(
            "non-existent-uuid",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 1, 5),
        )


def test_concurrent_registrations_and_reads():
    set_dataset_registry_capacity(50)
    num_threads = 10
    datasets_per_thread = 5

    def worker(worker_id: int):
        created_ids = []
        for i in range(datasets_per_thread):
            csv_content = f"date,ticker,market,close,currency\n2025-01-02,T{worker_id}_{i},US,100,USD\n".encode()
            meta = register_csv_dataset(csv_content, f"worker_{worker_id}_{i}.csv")
            created_ids.append(meta["dataset_id"])
        # Perform concurrent reads
        for did in created_ids:
            fetched = get_dataset_metadata(did)
            assert fetched["dataset_id"] == did
        return created_ids

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as executor:
        futures = [executor.submit(worker, w) for w in range(num_threads)]
        all_ids = []
        for f in concurrent.futures.as_completed(futures):
            all_ids.extend(f.result())

    assert len(all_ids) == num_threads * datasets_per_thread
    assert get_dataset_registry_size() == 50


def test_adjusted_close_ingestion_persistence_and_retrieval():
    """P0-C: adjusted_close and adj_close persist faithfully; missing stays None (never close)."""
    from app.db.models import PriceBarModel
    from app.db.session import get_db_session
    from app.market_data.repository import get_dataset_price_matrix_dataframe
    from app.market_data.service import get_dataset_rows
    from sqlalchemy import select

    csv_adj = (
        b"date,ticker,market,close,adjusted_close,currency\n"
        b"2025-01-02,AAPL,US,200.0,100.0,USD\n"
        b"2025-01-03,AAPL,US,204.0,102.0,USD\n"
        b"2025-01-06,AAPL,US,206.0,,USD\n"
    )
    meta = register_csv_dataset(csv_adj, "adj_close_test.csv")
    did = meta["dataset_id"]

    # Check DB PriceBarModel values directly
    with get_db_session() as session:
        bars = list(
            session.scalars(
                select(PriceBarModel)
                .where(PriceBarModel.dataset_id == did)
                .order_by(PriceBarModel.date.asc())
            ).all()
        )
        assert len(bars) == 3
        assert bars[0].close == pytest.approx(200.0)
        assert bars[0].adj_close == pytest.approx(100.0)
        assert bars[1].close == pytest.approx(204.0)
        assert bars[1].adj_close == pytest.approx(102.0)
        # Missing adjusted_close remains None (never silently replaced with raw close)
        assert bars[2].close == pytest.approx(206.0)
        assert bars[2].adj_close is None

        # Downstream price matrix uses adj_close when present, close when None
        df, _ = get_dataset_price_matrix_dataframe(session, did, ["AAPL:US"])
        assert list(df["AAPL:US"]) == pytest.approx([100.0, 102.0, 206.0])

    # Clear memory cache to force DB reload and verify both keys match
    clear_dataset_registry() if False else None  # keep DB; evict via capacity=1
    set_dataset_registry_capacity(1)
    register_csv_dataset(SAMPLE_CSV_B, "evict_me.csv")
    assert not is_dataset_cached(did)

    reloaded_rows = get_dataset_rows(did)
    assert reloaded_rows[0]["adj_close"] == pytest.approx(100.0)
    assert reloaded_rows[0]["adjusted_close"] == pytest.approx(100.0)
    assert reloaded_rows[0]["close"] == pytest.approx(200.0)
    assert reloaded_rows[2]["adj_close"] is None
    assert reloaded_rows[2]["adjusted_close"] is None


def test_lru_cache_eviction_preserves_db_datasets_snapshots_and_bars():
    """P0-D: Evicting from _DATASETS never deletes DatasetModel, snapshots, or price bars."""
    from app.auth.schemas import UserRegisterRequest
    from app.auth.service import register_user
    from app.db.models import DatasetModel, DatasetSnapshotModel, PriceBarModel
    from app.db.session import get_db_session
    from app.market_data.snapshot_service import create_dataset_snapshot
    from sqlalchemy import func, select

    from uuid import uuid4

    email = f"p0d_snap_{uuid4().hex[:8]}@domain.com"
    with get_db_session() as session:
        user = register_user(
            session,
            UserRegisterRequest(email=email, password="ValidPass123!"),
        )
        user_id = user.id

    set_dataset_registry_capacity(2)
    meta1 = register_csv_dataset(SAMPLE_CSV_A, "persist_a.csv", user_id=user_id)
    id1 = meta1["dataset_id"]

    with get_db_session() as session:
        from app.db.models import UserModel
        u = session.get(UserModel, user_id)
        snap = create_dataset_snapshot(id1, u, session, tag="p0d-snap")
        snap_id = snap.id

    register_csv_dataset(SAMPLE_CSV_B, "persist_b.csv")
    register_csv_dataset(SAMPLE_CSV_C, "persist_c.csv")

    assert not is_dataset_cached(id1)

    with get_db_session() as session:
        assert session.get(DatasetModel, id1) is not None
        assert session.get(DatasetSnapshotModel, snap_id) is not None
        bar_count = session.scalar(
            select(func.count()).select_from(PriceBarModel).where(PriceBarModel.dataset_id == id1)
        )
        assert bar_count == 1

    # Reloadable after eviction
    assert get_dataset_metadata(id1)["dataset_id"] == id1
