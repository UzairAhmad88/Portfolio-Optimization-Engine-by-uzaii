"""
Phase 5 Institutional-Grade Backtesting & Research Reliability Tests.
Covers all 14 required areas from Section 13 using hand-calculated synthetic examples
and independent analytical formulas (no circular production-code reuse).
"""

from __future__ import annotations

from datetime import date
import math
import numpy as np
import pandas as pd
import pytest

from app.backtesting.costs import (
    SlippageAndImpactConfig,
    TransactionCostConfig,
    assess_order_liquidity,
    calculate_detailed_slippage_and_impact,
    calculate_detailed_transaction_costs,
    calculate_turnover,
)
from app.backtesting.engine import run_portfolio_simulation
from app.backtesting.models import BacktestRequest
from app.backtesting.service import execute_backtest
from app.db.models import UserModel
from app.db.session import get_db_session
from app.market_data.service import add_corporate_actions_service, clear_dataset_registry, register_csv_dataset
from app.quant.optimization import OptimizationError


def test_signal_execution_timing_and_lookahead_prevention():
    # Construct 35 days of 2 assets: A rises steadily, B is flat, then at day 25 B spikes 5x
    dates = pd.bdate_range("2025-01-02", periods=35).strftime("%Y-%m-%d").tolist()
    a_prices = [100.0 * (1.005 ** i) for i in range(35)]
    b_prices = [100.0 * (1.001 ** i if i % 2 == 0 else 0.999 ** i) for i in range(35)]
    df_clean = pd.DataFrame({"A": a_prices, "B": b_prices}, index=dates)

    # Mutate future prices at day 25+ in df_future
    df_future = df_clean.copy()
    df_future.iloc[25:, df_future.columns.get_loc("B")] = [p * 5.0 for p in b_prices[25:]]

    _, _, rebs_clean = run_portfolio_simulation(
        df_clean,
        strategy_type="walk_forward_optimization",
        training_window=20,
        test_window=5,
        rebalance_frequency="buy_and_hold",
        optimization_objective="min_variance",
    )
    _, _, rebs_future = run_portfolio_simulation(
        df_future,
        strategy_type="walk_forward_optimization",
        training_window=20,
        test_window=5,
        rebalance_frequency="buy_and_hold",
        optimization_objective="min_variance",
    )

    # At day 25 (rebalance index 1: training [5..24], test [25..30]), future spike at 25+ MUST NOT affect weights!
    assert rebs_clean[0].post_weights == pytest.approx(rebs_future[0].post_weights)
    assert rebs_clean[1].post_weights == pytest.approx(rebs_future[1].post_weights)
    assert rebs_clean[1].training_end_date == dates[24]
    assert rebs_clean[1].test_start_date == dates[25]
    assert rebs_clean[1].training_end_date < rebs_clean[1].test_start_date


def test_itemized_transaction_cost_and_slippage_impact_accounting():
    legs = {"AAPL:US": 10_000.0, "MSFT:US": 5_000.0}
    cost_cfg = TransactionCostConfig(
        commission_bps=10.0,
        exchange_fee_bps=2.0,
        tax_bps=1.0,
        fixed_fee_per_trade=5.0,
        per_asset_fee_bps={"MSFT:US": 20.0},
    )
    bd = calculate_detailed_transaction_costs(legs, cost_cfg)
    # Commission: 10000*0.001 + 5000*0.002 = 10 + 10 = 20.0
    # Exchange: 15000*0.0002 = 3.0
    # Tax: 15000*0.0001 = 1.5
    # Fixed: 2 legs * 5.0 = 10.0
    assert bd.commission_cost == pytest.approx(20.0)
    assert bd.exchange_fee_cost == pytest.approx(3.0)
    assert bd.tax_cost == pytest.approx(1.5)
    assert bd.fixed_fee_cost == pytest.approx(10.0)
    assert bd.total_transaction_cost == pytest.approx(34.5)

    # Slippage + half-spread + sqrt volume impact
    slip_cfg = SlippageAndImpactConfig(
        fixed_slippage_bps=5.0,
        spread_bps=4.0,  # half-spread = 2 bps
        impact_coeff_bps=100.0,
    )
    # AAPL dollar vol = 1,000,000 -> participation = 0.01 -> sqrt(0.01)=0.1 -> 10 bps on 10,000 = $10
    # MSFT dollar vol missing -> impact = $0
    s_bd = calculate_detailed_slippage_and_impact(
        legs,
        {"AAPL:US": 1_000_000.0, "MSFT:US": None},
        slip_cfg,
    )
    assert s_bd.fixed_slippage_cost == pytest.approx(15_000.0 * 0.0005)
    assert s_bd.spread_cost == pytest.approx(15_000.0 * 0.0002)
    assert s_bd.market_impact_cost == pytest.approx(10.0)
    assert s_bd.total_slippage_cost == pytest.approx(7.5 + 3.0 + 10.0)


def test_liquidity_constraints_and_missing_volume():
    # Exceeding 10% participation cap
    la = assess_order_liquidity(
        asset="LOWLIQ:PSX",
        order_notional=50_000.0,
        close_price=100.0,
        volume=2_000.0,  # dollar volume = 200,000 -> 25% participation
        max_participation_rate=0.10,
    )
    assert la.dollar_volume == pytest.approx(200_000.0)
    assert la.participation_rate == pytest.approx(0.25)
    assert la.max_fillable_notional == pytest.approx(20_000.0)
    assert la.unfilled_notional == pytest.approx(30_000.0)
    assert la.warning is not None and "exceeds max participation" in la.warning

    # Missing volume with participation cap emits warning
    la_miss = assess_order_liquidity(
        asset="NOVOL:US",
        order_notional=10_000.0,
        close_price=50.0,
        volume=None,
        max_participation_rate=0.10,
    )
    assert la_miss.warning is not None and "unavailable" in la_miss.warning


def test_portfolio_cash_reconciliation_and_partial_investment():
    # 60% invested in A, 40% held in cash (zero return on cash)
    dates = ["2025-01-02", "2025-01-03", "2025-01-06"]
    prices = pd.DataFrame({"A": [100.0, 110.0, 110.0]}, index=dates)
    metrics, curve, rebs = run_portfolio_simulation(
        prices,
        strategy_type="target_weights",
        target_weights={"A": 0.6},
        rebalance_frequency="buy_and_hold",
        initial_capital=100_000.0,
        transaction_cost_bps=0.0,
        slippage_bps=0.0,
    )
    assert rebs[0].cash_after == pytest.approx(40_000.0)
    # Day 1: A rises +10% on 60k -> 66k + 40k cash = 106k
    assert curve[1].portfolio_value_gross == pytest.approx(106_000.0)
    assert curve[1].portfolio_value_net == pytest.approx(106_000.0)
    assert metrics.final_value_net == pytest.approx(106_000.0)


def test_cagr_hand_calculated_and_benchmark_metrics():
    # Exact 253 dates = 252 return periods (1.0 year)
    # Asset doubles linearly in log space from 100 to 121 (+21% total return)
    dates = pd.bdate_range("2025-01-02", periods=253).strftime("%Y-%m-%d").tolist()
    daily_factor = 1.21 ** (1.0 / 252.0)
    p_vals = [100.0 * (daily_factor ** i) for i in range(253)]
    b_factor = 1.10 ** (1.0 / 252.0)
    b_vals = [100.0 * (b_factor ** i) for i in range(253)]

    prices = pd.DataFrame({"P": p_vals}, index=dates)
    bench_rets = pd.Series(b_vals, index=dates).pct_change().dropna()

    metrics, _, _ = run_portfolio_simulation(
        prices,
        strategy_type="target_weights",
        target_weights={"P": 1.0},
        rebalance_frequency="buy_and_hold",
        initial_capital=100_000.0,
        transaction_cost_bps=0.0,
        slippage_bps=0.0,
        periods_per_year=252,
        risk_free_rate=0.02,
        benchmark_returns=bench_rets,
    )
    # Exact 1.0 year CAGR must equal 21.0% (not 253/252 distorted!)
    assert metrics.cagr_net == pytest.approx(0.21, rel=1e-5)
    assert metrics.win_rate_net == pytest.approx(1.0)
    assert metrics.benchmark_cagr == pytest.approx(0.10, rel=1e-5)
    assert metrics.benchmark_cumulative_return == pytest.approx(0.10, rel=1e-5)


def test_turnover_and_failed_optimizer_raises():
    assert calculate_turnover({"A": 0.5, "B": 0.5}, {"A": 0.8, "B": 0.2}) == pytest.approx(0.3)

    # Constant prices -> fewer than 5 non-NaN or degenerate returns / tiny window raises OptimizationError/ValueError
    dates = pd.bdate_range("2025-01-02", periods=10).strftime("%Y-%m-%d").tolist()
    prices = pd.DataFrame({"A": [100.0] * 10, "B": [100.0] * 10}, index=dates)
    with pytest.raises((OptimizationError, ValueError)):
        run_portfolio_simulation(
            prices,
            strategy_type="walk_forward_optimization",
            training_window=3,
            test_window=2,
        )


def test_execute_backtest_reproducibility_disclosures_and_pit_ca():
    clear_dataset_registry()
    csv_bytes = (
        b"date,ticker,market,close,volume,currency\n"
        b"2025-01-02,AAPL,US,100.0,1000000,USD\n"
        b"2025-01-03,AAPL,US,102.0,1000000,USD\n"
        b"2025-01-06,AAPL,US,52.0,2000000,USD\n"
        b"2025-01-02,SPY,US,500.0,5000000,USD\n"
        b"2025-01-03,SPY,US,505.0,5000000,USD\n"
        b"2025-01-06,SPY,US,510.0,5000000,USD\n"
    )
    ds = register_csv_dataset(csv_bytes, filename="bt_phase5.csv")
    ds_id = ds["dataset_id"]

    add_corporate_actions_service(
        [
            {
                "asset_id": "AAPL:US",
                "ticker": "AAPL",
                "market": "US",
                "event_type": "stock_split",
                "effective_date": "2025-01-06",
                "announcement_date": "2024-12-20",
                "value": 2.0,
                "currency": "USD",
                "source": "test",
                "is_point_in_time_verified": True,
            }
        ],
        dataset_id=ds_id,
    )

    req = BacktestRequest(
        dataset_id=ds_id,
        name="Phase 5 Reproducibility Test",
        strategy_type="target_weights",
        assets=["AAPL:US"],
        weights={"AAPL:US": 1.0},
        rebalance_frequency="buy_and_hold",
        initial_capital=100_000.0,
        transaction_cost_bps=10.0,
        exchange_fee_bps=2.0,
        slippage_bps=5.0,
        use_point_in_time=True,
        as_of_date=date(2025, 1, 6),
        strict_pit=True,
    )
    with get_db_session() as session:
        admin_user = session.get(UserModel, "bt-admin-p5")
        if admin_user is None:
            admin_user = UserModel(id="bt-admin-p5", email="btadmin-p5@test.local", hashed_password="x", role="admin")
            session.add(admin_user)
            session.commit()
            session.refresh(admin_user)
        res1 = execute_backtest(req, admin_user, session)
        res2 = execute_backtest(req, admin_user, session)

    assert res1.reproducibility is not None
    assert res1.reproducibility["engine_version"] == "5.0"
    assert res1.reproducibility["dataset_hash"] == ds["content_sha256"]
    assert res1.reproducibility["execution_timing"] == "signal_t_minus_1_execute_t_close"
    assert len(res1.disclosures) >= 3
    assert any("SIMULATED PERFORMANCE" in d for d in res1.disclosures)
    assert any("SURVIVORSHIP BIAS" in d for d in res1.disclosures)
    # Exact reproducibility across runs
    assert res1.metrics.final_value_net == pytest.approx(res2.metrics.final_value_net)
    assert res1.metrics.total_exchange_fee_costs > 0.0
