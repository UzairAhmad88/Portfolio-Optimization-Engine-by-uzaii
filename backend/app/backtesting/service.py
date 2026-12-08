"""
Service layer for portfolio backtesting: orchestrates data preparation,
simulation engine execution, PostgreSQL persistence, and access authorization.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backtesting.costs import SlippageAndImpactConfig, TransactionCostConfig
from app.backtesting.data import prepare_backtest_data
from app.backtesting.engine import run_portfolio_simulation
from app.backtesting.models import (
    BacktestListItem,
    BacktestRequest,
    BacktestResponse,
    BacktestSummaryMetrics,
    EquityPoint,
    RebalanceEvent,
)
from app.db.models import BacktestRunModel, UserModel
from app.market_data.snapshot_service import (
    create_dataset_snapshot,
    resolve_snapshot_price_panel,
)


def execute_backtest(
    request: BacktestRequest,
    current_user: UserModel,
    session: Session,
) -> BacktestResponse:
    """
    Executes a historical backtest simulation and persists results in the database.
    Supports immutable dataset snapshot replay or on-the-fly auto-snapshotting.
    """
    snapshot_used_id: str | None = None
    snapshot_provenance: dict[str, Any] | None = None

    # 1. Prepare historical price panel and validate asset/dataset access
    if request.snapshot_id:
        # Immutable Snapshot Replay Path: strict cryptographic verification & decoupling
        clean_prices, resolved_assets, currency, periods_per_year, snapshot_provenance = (
            resolve_snapshot_price_panel(
                snapshot_id=request.snapshot_id,
                user=current_user,
                session=session,
                requested_assets=request.assets,
                start_date=request.start_date,
                end_date=request.end_date,
                adjustment_type=request.adjustment_type,
                min_required_observations=request.training_window + 2
                if request.strategy_type == "walk_forward_optimization"
                else 2,
                expected_dataset_id=request.dataset_id,
            )
        )
        snapshot_used_id = request.snapshot_id
        warnings = [
            f"Replayed frozen dataset snapshot '{request.snapshot_id}' "
            f"(digest={snapshot_provenance['manifest_sha256'][:16]}...)."
        ]
    elif request.auto_snapshot:
        # Automatic Snapshot Creation Path: freeze inputs prior to simulation execution
        snap = create_dataset_snapshot(
            dataset_id=request.dataset_id,
            user=current_user,
            session=session,
            tag=f"auto_bt_{uuid4().hex[:8]}",
            description=f"Auto-snapshot for backtest: {request.name}",
            snapshot_type="auto_backtest",
            as_of_date=request.as_of_date or request.end_date,
            strict_pit=request.strict_pit,
            adjustment_policy_version="2026.1",
        )
        clean_prices, resolved_assets, currency, periods_per_year, snapshot_provenance = (
            resolve_snapshot_price_panel(
                snapshot_id=snap.id,
                user=current_user,
                session=session,
                requested_assets=request.assets,
                start_date=request.start_date,
                end_date=request.end_date,
                adjustment_type=request.adjustment_type,
                min_required_observations=request.training_window + 2
                if request.strategy_type == "walk_forward_optimization"
                else 2,
                expected_dataset_id=request.dataset_id,
            )
        )
        snapshot_used_id = snap.id
        warnings = [
            f"Created and bound frozen dataset snapshot '{snap.id}' "
            f"(digest={snapshot_provenance['manifest_sha256'][:16]}...)."
        ]
    else:
        # Legacy/Operational Path: prepare_backtest_data
        clean_prices, resolved_assets, currency, periods_per_year, warnings = prepare_backtest_data(
            dataset_id=request.dataset_id,
            requested_assets=request.assets,
            start_date=request.start_date,
            end_date=request.end_date,
            user=current_user,
            session=session,
            min_required_observations=request.training_window + 2
            if request.strategy_type == "walk_forward_optimization"
            else 2,
            use_point_in_time=request.use_point_in_time,
            as_of_date=request.as_of_date,
            strict_pit=request.strict_pit,
            adjustment_type=request.adjustment_type,
        )


    # Map weights to canonical resolved asset IDs
    canonical_weights: dict[str, float] | None = None
    if request.weights:
        canonical_weights = {}
        for aid in resolved_assets:
            ticker = aid.split(":")[0]
            if aid in request.weights:
                canonical_weights[aid] = float(request.weights[aid])
            elif ticker in request.weights:
                canonical_weights[aid] = float(request.weights[ticker])
            else:
                canonical_weights[aid] = 0.0

    # 2. Run simulation engine with itemized cost/slippage & optional benchmark
    cost_cfg = TransactionCostConfig(
        commission_bps=request.transaction_cost_bps,
        exchange_fee_bps=request.exchange_fee_bps,
        tax_bps=request.tax_bps,
        fixed_fee_per_trade=request.fixed_fee_per_trade,
    )
    slip_cfg = SlippageAndImpactConfig(
        fixed_slippage_bps=request.slippage_bps,
        spread_bps=request.spread_bps,
        impact_coeff_bps=request.impact_coeff_bps,
        max_participation_rate=request.max_participation_rate,
    )
    volumes_df = getattr(clean_prices, "attrs", {}).get("volume_df")
    benchmark_rets = None
    if request.benchmark_asset:
        b_key = request.benchmark_asset.strip().upper()
        matched_col = next(
            (c for c in clean_prices.columns if c == b_key or c.split(":")[0] == b_key),
            None,
        )
        if matched_col is not None:
            benchmark_rets = clean_prices[matched_col].pct_change().dropna()

    metrics, equity_curve, rebalance_events = run_portfolio_simulation(
        prices=clean_prices,
        strategy_type=request.strategy_type,
        target_weights=canonical_weights,
        rebalance_frequency=request.rebalance_frequency,
        initial_capital=request.initial_capital,
        transaction_cost_bps=request.transaction_cost_bps,
        slippage_bps=request.slippage_bps,
        training_window=request.training_window,
        test_window=request.test_window,
        optimization_objective=request.optimization_objective,
        periods_per_year=periods_per_year,
        risk_free_rate=request.risk_free_rate,
        cost_config=cost_cfg,
        slippage_config=slip_cfg,
        volumes=volumes_df,
        benchmark_returns=benchmark_rets,
    )

    # Surface any optimizer or liquidity warnings from rebalance events
    for ev in rebalance_events:
        for sw in ev.solver_warnings:
            msg = f"[{ev.date}] {sw}"
            if msg not in warnings:
                warnings.append(msg)
        for lw in ev.liquidity_warnings:
            msg = f"[{ev.date}] Liquidity: {lw}"
            if msg not in warnings:
                warnings.append(msg)

    # 3. Persist run record
    backtest_id = str(uuid4())
    now_utc = datetime.now(timezone.utc)

    eff_start = date.fromisoformat(metrics.effective_start_date) if metrics.effective_start_date else None
    eff_end = date.fromisoformat(metrics.effective_end_date) if metrics.effective_end_date else None

    run_record = BacktestRunModel(
        id=backtest_id,
        user_id=current_user.id,
        dataset_id=request.dataset_id,
        snapshot_id=snapshot_used_id,
        name=request.name,
        strategy_type=request.strategy_type,
        rebalance_frequency=request.rebalance_frequency,
        initial_capital=request.initial_capital,
        transaction_cost_bps=request.transaction_cost_bps,
        slippage_bps=request.slippage_bps,
        start_date=eff_start,
        end_date=eff_end,
        status="completed",
        strategy_config_json=json.dumps(request.model_dump(mode="json")),
        summary_metrics_json=json.dumps(metrics.model_dump(mode="json")),
        equity_curve_json=json.dumps([pt.model_dump(mode="json") for pt in equity_curve]),
        rebalance_events_json=json.dumps([ev.model_dump(mode="json") for ev in rebalance_events]),
        created_at=now_utc,
    )

    session.add(run_record)
    session.commit()
    session.refresh(run_record)

    dataset_hash: str | None = None
    if snapshot_provenance and "manifest_sha256" in snapshot_provenance:
        dataset_hash = snapshot_provenance["manifest_sha256"]
    else:
        try:
            from app.market_data.repository import get_dataset_by_id
            ds_model = get_dataset_by_id(session, request.dataset_id)
            if ds_model is not None:
                dataset_hash = ds_model.content_sha256
        except Exception:
            pass

    reproducibility_meta = {
        "engine_version": "5.0",
        "dataset_id": request.dataset_id,
        "dataset_hash": dataset_hash,
        "snapshot_id": snapshot_used_id,
        "execution_timing": request.execution_timing,
        "strategy_type": request.strategy_type,
        "rebalance_frequency": request.rebalance_frequency,
        "optimization_objective": request.optimization_objective if request.strategy_type == "walk_forward_optimization" else None,
        "training_window": request.training_window if request.strategy_type == "walk_forward_optimization" else None,
        "test_window": request.test_window if request.strategy_type == "walk_forward_optimization" else None,
        "out_of_sample_classification": (
            "walk_forward_out_of_sample"
            if request.strategy_type == "walk_forward_optimization"
            else "static_historical_simulation"
        ),
        "periods_per_year": periods_per_year,
        "risk_free_rate": request.risk_free_rate,
        "effective_start_date": metrics.effective_start_date,
        "effective_end_date": metrics.effective_end_date,
        "benchmark_asset": request.benchmark_asset,
        "cost_assumptions": {
            "commission_bps": request.transaction_cost_bps,
            "exchange_fee_bps": request.exchange_fee_bps,
            "tax_bps": request.tax_bps,
            "fixed_fee_per_trade": request.fixed_fee_per_trade,
            "fixed_slippage_bps": request.slippage_bps,
            "spread_bps": request.spread_bps,
            "impact_coeff_bps": request.impact_coeff_bps,
            "max_participation_rate": request.max_participation_rate,
        },
    }

    disclosures = [
        "SIMULATED PERFORMANCE: Results are historical simulations, not actual brokerage executions, and do not guarantee future performance.",
        "SURVIVORSHIP BIAS: User-supplied CSV datasets do not automatically include delisted securities or historical index constituents.",
        "EXECUTION MODEL LIMITATION: Daily close-to-close execution and parametric slippage/impact approximations are used because intraday order-book and live bid/ask quotes are unavailable.",
    ]

    return BacktestResponse(
        id=backtest_id,
        dataset_id=request.dataset_id,
        snapshot_id=snapshot_used_id,
        user_id=current_user.id,
        name=request.name,
        strategy_type=request.strategy_type,
        rebalance_frequency=request.rebalance_frequency,
        initial_capital=request.initial_capital,
        transaction_cost_bps=request.transaction_cost_bps,
        slippage_bps=request.slippage_bps,
        status="completed",
        created_at=now_utc.isoformat(),
        metrics=metrics,
        equity_curve=equity_curve,
        rebalance_events=rebalance_events,
        warnings=warnings,
        point_in_time_metadata=getattr(clean_prices, "attrs", {}).get("pit_metadata"),
        snapshot_provenance=snapshot_provenance,
        reproducibility=reproducibility_meta,
        disclosures=disclosures,
    )



def list_user_backtests(
    current_user: UserModel,
    session: Session,
    limit: int = 50,
    offset: int = 0,
) -> list[BacktestListItem]:
    """
    Lists backtests belonging to the current user, ordered by creation date descending.
    Admins can view all backtests.
    """
    stmt = select(BacktestRunModel)
    if current_user.role != "admin":
        stmt = stmt.where(BacktestRunModel.user_id == current_user.id)

    stmt = stmt.order_by(BacktestRunModel.created_at.desc()).limit(limit).offset(offset)
    records = session.scalars(stmt).all()

    items: list[BacktestListItem] = []
    for r in records:
        m = r.get_summary_metrics()
        items.append(
            BacktestListItem(
                id=r.id,
                dataset_id=r.dataset_id,
                snapshot_id=r.snapshot_id,
                user_id=r.user_id,
                name=r.name,
                strategy_type=r.strategy_type,
                rebalance_frequency=r.rebalance_frequency,
                initial_capital=float(r.initial_capital),
                final_value_net=float(m.get("final_value_net", r.initial_capital)),
                cumulative_return_net=float(m.get("cumulative_return_net", 0.0)),
                cagr_net=float(m.get("cagr_net", 0.0)),
                sharpe_ratio_net=m.get("sharpe_ratio_net"),
                max_drawdown_net=float(m.get("max_drawdown_net", 0.0)),
                status=r.status,
                created_at=r.created_at.isoformat(),
            )
        )
    return items


def get_backtest_by_id(
    backtest_id: str,
    current_user: UserModel,
    session: Session,
) -> BacktestResponse:
    """
    Retrieves full backtest run results by ID, enforcing user authorization.
    """
    record = session.get(BacktestRunModel, backtest_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest run '{backtest_id}' not found.",
        )

    if record.user_id and record.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view this backtest simulation.",
        )

    metrics_dict = record.get_summary_metrics()
    equity_curve_raw = record.get_equity_curve()
    rebalance_events_raw = record.get_rebalance_events()

    metrics = BacktestSummaryMetrics(**metrics_dict)
    equity_curve = [EquityPoint(**pt) for pt in equity_curve_raw]
    rebalance_events = [RebalanceEvent(**ev) for ev in rebalance_events_raw]

    stored_warnings: list[str] = []
    for ev in rebalance_events:
        for sw in ev.solver_warnings:
            msg = f"[{ev.date}] {sw}"
            if msg not in stored_warnings:
                stored_warnings.append(msg)

    return BacktestResponse(
        id=record.id,
        dataset_id=record.dataset_id,
        snapshot_id=record.snapshot_id,
        user_id=record.user_id,
        name=record.name,
        strategy_type=record.strategy_type,
        rebalance_frequency=record.rebalance_frequency,
        initial_capital=float(record.initial_capital),
        transaction_cost_bps=float(record.transaction_cost_bps),
        slippage_bps=float(record.slippage_bps),
        status=record.status,
        created_at=record.created_at.isoformat(),
        metrics=metrics,
        equity_curve=equity_curve,
        rebalance_events=rebalance_events,
        warnings=stored_warnings,
        point_in_time_metadata=None,
        snapshot_provenance=record.snapshot.get_manifest() if record.snapshot else None,
    )


def delete_backtest_by_id(
    backtest_id: str,
    current_user: UserModel,
    session: Session,
) -> dict[str, str]:
    """
    Deletes a persistent backtest run by ID, enforcing user authorization.
    """
    record = session.get(BacktestRunModel, backtest_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest run '{backtest_id}' not found.",
        )

    if record.user_id and record.user_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to delete this backtest simulation.",
        )

    session.delete(record)
    session.commit()
    return {"status": "deleted", "id": backtest_id}
