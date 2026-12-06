"""
Core quantitative backtesting simulation engine.

Executes reproducible historical simulations with explicit accounting for:
- Wealth compounding (discrete simple returns).
- Asset weight drift between rebalance dates.
- Scheduled rebalancing (buy-and-hold, daily, weekly, monthly, quarterly).
- Transaction costs (basis-point commissions on traded notional).
- Slippage friction (basis-point price impact on traded notional).
- Chronological walk-forward optimization with zero look-ahead bias.

Independent of web frameworks or external I/O.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
import numpy as np
import pandas as pd

from app.backtesting.costs import (
    SlippageAndImpactConfig,
    TransactionCostConfig,
    assess_order_liquidity,
    calculate_detailed_slippage_and_impact,
    calculate_detailed_transaction_costs,
    calculate_slippage_cost,
    calculate_traded_notional,
    calculate_transaction_cost,
    calculate_turnover,
)
from app.backtesting.metrics import compute_backtest_metrics
from app.backtesting.models import (
    BacktestResponse,
    BacktestSummaryMetrics,
    EquityPoint,
    OptimizationObjective,
    RebalanceEvent,
    RebalanceFrequency,
    StrategyType,
)
from app.quant.constraints import InvestmentConstraints
from app.quant.covariance import covariance_matrix
from app.quant.optimization import (
    OptimizationError,
    optimize_maximum_sharpe,
    optimize_minimum_variance,
)
from app.quant.returns import simple_returns


def _is_rebalance_due(
    frequency: RebalanceFrequency,
    current_date_str: str,
    prev_date_str: str,
    days_since_rebalance: int,
) -> bool:
    """
    Determines if a scheduled rebalance event is triggered on the current date.
    Uses calendar boundary transitions to align with institutional accounting conventions.
    """
    if frequency == "buy_and_hold":
        return False
    if frequency == "daily":
        return True
    if frequency == "weekly":
        # Check if week has changed (using ISO week or 5-day cycle)
        curr_dt = pd.to_datetime(current_date_str)
        prev_dt = pd.to_datetime(prev_date_str)
        return curr_dt.isocalendar().week != prev_dt.isocalendar().week
    if frequency == "monthly":
        # Check if calendar month (YYYY-MM) changed
        return current_date_str[:7] != prev_date_str[:7]
    if frequency == "quarterly":
        # Check if calendar quarter changed
        curr_m = int(current_date_str[5:7])
        prev_m = int(prev_date_str[5:7])
        curr_q = (curr_m - 1) // 3
        prev_q = (prev_m - 1) // 3
        return curr_q != prev_q
    return False


@dataclass(frozen=True)
class WalkForwardSolveResult:
    """Structured result from walk-forward optimization including solver status and warnings."""

    weights: dict[str, float]
    solver_status: str
    solver_warnings: list[str] = field(default_factory=list)


def _solve_walk_forward_weights(
    train_prices: pd.DataFrame,
    assets: list[str],
    objective: OptimizationObjective,
    risk_free_rate: float,
    periods_per_year: int,
) -> WalkForwardSolveResult:
    """
    Optimizes portfolio weights strictly using in-sample training window prices.
    Enforces that zero future observations leak into the estimation and never
    silently hides optimizer failures.
    """
    n_assets = len(assets)
    if n_assets == 0:
        raise OptimizationError("Walk-forward optimization requires at least 1 asset.")
    if n_assets == 1:
        return WalkForwardSolveResult(
            weights={assets[0]: 1.0},
            solver_status="single_asset",
            solver_warnings=[],
        )

    if len(train_prices) < 5:
        raise OptimizationError(
            f"Walk-forward optimization requires at least 5 price bars in training window (got {len(train_prices)})."
        )

    ret_df = simple_returns(train_prices).dropna(how="any").astype(float)
    if len(ret_df) < 5:
        raise OptimizationError(
            f"Walk-forward optimization requires at least 5 aligned return observations (got {len(ret_df)})."
        )

    exp_rets = ret_df.mean() * periods_per_year
    cov_df = covariance_matrix(
        ret_df,
        method="ledoit_wolf",
        annualized=True,
        periods_per_year=periods_per_year,
    )

    constraints = InvestmentConstraints(
        allow_short=False,
        default_min_weight=0.0,
        default_max_weight=1.0,
    )

    solver_warnings: list[str] = []

    if objective == "max_sharpe":
        opt_res = optimize_maximum_sharpe(
            assets=assets,
            expected_returns=exp_rets,
            cov_matrix=cov_df,
            constraints=constraints,
            risk_free_rate=risk_free_rate,
            annualized=True,
            periods_per_year=periods_per_year,
        )
        if opt_res.converged and opt_res.is_feasible:
            return WalkForwardSolveResult(
                weights={a: float(opt_res.weights.get(a, 0.0)) for a in assets},
                solver_status=opt_res.solver_status.value,
                solver_warnings=list(opt_res.warnings),
            )
        solver_warnings.append(
            f"Max-Sharpe solver did not produce a feasible solution "
            f"(status={opt_res.solver_status.value}: {opt_res.solver_message}); "
            f"falling back to Minimum-Variance."
        )
        solver_warnings.extend(opt_res.warnings)

        # Explicit documented fallback to Minimum-Variance
        min_var_res = optimize_minimum_variance(
            assets=assets,
            expected_returns=exp_rets,
            cov_matrix=cov_df,
            constraints=constraints,
            annualized=True,
            periods_per_year=periods_per_year,
        )
        if min_var_res.converged and min_var_res.is_feasible:
            solver_warnings.extend(min_var_res.warnings)
            return WalkForwardSolveResult(
                weights={a: float(min_var_res.weights.get(a, 0.0)) for a in assets},
                solver_status="fallback_min_variance",
                solver_warnings=solver_warnings,
            )
        raise OptimizationError(
            f"Walk-forward optimization failed for both max_sharpe ({opt_res.solver_message}) "
            f"and min_variance fallback ({min_var_res.solver_message})."
        )

    # Minimum-Variance objective
    opt_res = optimize_minimum_variance(
        assets=assets,
        expected_returns=exp_rets,
        cov_matrix=cov_df,
        constraints=constraints,
        annualized=True,
        periods_per_year=periods_per_year,
    )
    if opt_res.converged and opt_res.is_feasible:
        return WalkForwardSolveResult(
            weights={a: float(opt_res.weights.get(a, 0.0)) for a in assets},
            solver_status=opt_res.solver_status.value,
            solver_warnings=list(opt_res.warnings),
        )

    raise OptimizationError(
        f"Walk-forward min_variance optimization failed "
        f"(status={opt_res.solver_status.value}): {opt_res.solver_message}"
    )


def run_portfolio_simulation(
    prices: pd.DataFrame,
    strategy_type: StrategyType = "target_weights",
    target_weights: dict[str, float] | None = None,
    rebalance_frequency: RebalanceFrequency = "monthly",
    initial_capital: float = 100_000.0,
    transaction_cost_bps: float = 10.0,
    slippage_bps: float = 5.0,
    training_window: int = 126,
    test_window: int = 21,
    optimization_objective: OptimizationObjective = "max_sharpe",
    periods_per_year: int = 252,
    risk_free_rate: float = 0.02,
    cost_config: TransactionCostConfig | None = None,
    slippage_config: SlippageAndImpactConfig | None = None,
    volumes: pd.DataFrame | None = None,
    benchmark_returns: pd.Series | None = None,
) -> tuple[BacktestSummaryMetrics, list[EquityPoint], list[RebalanceEvent]]:
    """
    Executes a pure numerical historical backtest simulation.

    Timing convention ('signal_t_minus_1_execute_t_close'):
    - Walk-forward optimization at date t uses prices strictly prior to t (prices.iloc[:curr_loc]).
    - Rebalance trades execute at date t close, and returns are earned over [t, t+1].

    Returns:
        tuple of (BacktestSummaryMetrics, list[EquityPoint], list[RebalanceEvent]).
    """
    all_dates = list(prices.index)
    assets = list(prices.columns)
    n_assets = len(assets)

    if n_assets == 0 or len(all_dates) < 2:
        raise ValueError("Prices panel must contain at least 1 asset and 2 trading days.")

    eff_cost_cfg = cost_config or TransactionCostConfig(commission_bps=transaction_cost_bps)
    eff_slip_cfg = slippage_config or SlippageAndImpactConfig(fixed_slippage_bps=slippage_bps)

    # 1. Determine simulation start index
    if strategy_type == "walk_forward_optimization":
        if len(all_dates) <= training_window + 1:
            raise ValueError(
                f"Walk-forward optimization requires at least {training_window + 2} observations "
                f"(received {len(all_dates)})."
            )
        start_idx = training_window
    else:
        start_idx = 0

    sim_dates = all_dates[start_idx:]
    n_sim_days = len(sim_dates)

    # 2. Inception Allocation on day 0 of simulation (sim_dates[0])
    date_0 = sim_dates[0]
    init_solver_status: str | None = None
    init_solver_warnings: list[str] = []
    init_train_start: str | None = None
    init_train_end: str | None = None
    init_test_start: str | None = None
    init_test_end: str | None = None
    if strategy_type == "walk_forward_optimization":
        train_slice = prices.iloc[0:start_idx]
        init_train_start = str(train_slice.index[0])
        init_train_end = str(train_slice.index[-1])
        init_test_start = str(date_0)
        init_test_end = str(sim_dates[min(n_sim_days - 1, test_window)])
        solve_res = _solve_walk_forward_weights(
            train_prices=train_slice,
            assets=assets,
            objective=optimization_objective,
            risk_free_rate=risk_free_rate,
            periods_per_year=periods_per_year,
        )
        current_target_w = solve_res.weights
        init_solver_status = solve_res.solver_status
        init_solver_warnings = solve_res.solver_warnings
    elif strategy_type == "equal_weight":
        current_target_w = {a: 1.0 / n_assets for a in assets}
    else:
        current_target_w = {}
        for a in assets:
            if target_weights:
                w_val = target_weights.get(a, target_weights.get(a.split(":")[0], 0.0))
                current_target_w[a] = float(w_val)
            else:
                current_target_w[a] = 1.0 / n_assets

    def _dollar_vols_at(dt_str: str) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for a in assets:
            vol_val = None
            if volumes is not None and dt_str in volumes.index and a in volumes.columns:
                raw_v = volumes.loc[dt_str, a]
                if pd.notna(raw_v) and float(raw_v) > 0:
                    vol_val = float(raw_v) * float(prices.loc[dt_str, a])
            out[a] = vol_val
        return out

    def _liquidity_warnings_at(dt_str: str, legs: dict[str, float]) -> list[str]:
        if eff_slip_cfg.max_participation_rate is None:
            return []
        warns: list[str] = []
        for a, notional in legs.items():
            if notional <= 0.0:
                continue
            vol_raw = None
            if volumes is not None and dt_str in volumes.index and a in volumes.columns:
                rv = volumes.loc[dt_str, a]
                if pd.notna(rv):
                    vol_raw = float(rv)
            la = assess_order_liquidity(
                asset=a,
                order_notional=notional,
                close_price=float(prices.loc[dt_str, a]),
                volume=vol_raw,
                max_participation_rate=eff_slip_cfg.max_participation_rate,
            )
            if la.warning:
                warns.append(la.warning)
        return warns

    # Inception transaction costs & cash accounting
    v_gross = float(initial_capital)
    v_net = float(initial_capital)

    init_legs = {a: v_net * max(0.0, current_target_w[a]) for a in assets}
    init_traded_notional = sum(init_legs.values())
    init_cost_bd = calculate_detailed_transaction_costs(init_legs, eff_cost_cfg)
    init_slip_bd = calculate_detailed_slippage_and_impact(init_legs, _dollar_vols_at(date_0), eff_slip_cfg)
    init_liq_warnings = _liquidity_warnings_at(date_0, init_legs)
    init_trans_cost = init_cost_bd.total_transaction_cost
    init_slip_cost = init_slip_bd.total_slippage_cost
    init_total_friction = init_trans_cost + init_slip_cost

    v_net -= init_total_friction
    target_w_sum = sum(current_target_w.values())
    cash_gross = max(0.0, v_gross * (1.0 - target_w_sum))
    cash_net = max(0.0, v_net * (1.0 - target_w_sum))

    rebalance_events: list[RebalanceEvent] = [
        RebalanceEvent(
            date=date_0,
            reason="Initial Allocation",
            turnover=min(1.0, target_w_sum),
            traded_notional=init_traded_notional,
            transaction_cost=init_trans_cost,
            slippage_cost=init_slip_cost,
            portfolio_value_before=initial_capital,
            portfolio_value_after=v_net,
            pre_weights={a: 0.0 for a in assets},
            post_weights=dict(current_target_w),
            solver_status=init_solver_status,
            solver_warnings=init_solver_warnings,
            cash_before=initial_capital,
            cash_after=cash_net,
            commission_cost=init_cost_bd.commission_cost,
            exchange_fee_cost=init_cost_bd.exchange_fee_cost,
            tax_cost=init_cost_bd.tax_cost,
            fixed_fee_cost=init_cost_bd.fixed_fee_cost,
            market_impact_cost=init_slip_bd.market_impact_cost,
            training_start_date=init_train_start,
            training_end_date=init_train_end,
            test_start_date=init_test_start,
            test_end_date=init_test_end,
            liquidity_warnings=init_liq_warnings,
        )
    ]

    total_turnover = min(1.0, target_w_sum)
    total_trans_costs = init_trans_cost
    total_slip_costs = init_slip_cost
    total_comm_costs = init_cost_bd.commission_cost
    total_exch_costs = init_cost_bd.exchange_fee_cost
    total_tax_costs = init_cost_bd.tax_cost
    total_fixed_costs = init_cost_bd.fixed_fee_cost
    total_impact_costs = init_slip_bd.market_impact_cost
    num_rebalances = 1

    # Establish initial asset holdings
    holdings_gross = {a: v_gross * current_target_w[a] for a in assets}
    holdings_net = {a: v_net * current_target_w[a] for a in assets}

    equity_curve: list[EquityPoint] = [
        EquityPoint(
            date=date_0,
            portfolio_value_net=v_net,
            portfolio_value_gross=v_gross,
            return_net=0.0,
            return_gross=0.0,
            drawdown_net=0.0,
            drawdown_gross=0.0,
        )
    ]

    daily_rets_net: list[float] = []
    daily_rets_gross: list[float] = []

    peak_gross = v_gross
    peak_net = v_net

    days_since_rebalance = 0

    # 3. Step forward through historical trading days
    for step_i in range(1, n_sim_days):
        d_prev = sim_dates[step_i - 1]
        d_curr = sim_dates[step_i]

        p_prev = prices.loc[d_prev]
        p_curr = prices.loc[d_curr]

        # Asset returns
        asset_rets = {a: (float(p_curr[a]) / float(p_prev[a])) - 1.0 for a in assets}

        # Value before rebalancing on d_curr
        v_gross_prev = v_gross
        v_net_prev = v_net

        holdings_gross = {a: holdings_gross[a] * (1.0 + asset_rets[a]) for a in assets}
        v_gross = sum(holdings_gross.values()) + cash_gross

        holdings_net = {a: holdings_net[a] * (1.0 + asset_rets[a]) for a in assets}
        v_net_pre = sum(holdings_net.values()) + cash_net

        # Drifted weights before rebalance
        if v_net_pre > 0.0:
            drifted_weights = {a: holdings_net[a] / v_net_pre for a in assets}
        else:
            drifted_weights = {a: 0.0 for a in assets}

        days_since_rebalance += 1

        # Check if rebalance is triggered on d_curr
        is_reb = _is_rebalance_due(rebalance_frequency, d_curr, d_prev, days_since_rebalance)

        if strategy_type == "walk_forward_optimization":
            # For walk-forward, rebalance can also be driven by test_window
            if days_since_rebalance >= test_window:
                is_reb = True

        v_net_post = v_net_pre

        if is_reb:
            # Determine new target weights
            reb_solver_status: str | None = None
            reb_solver_warnings: list[str] = []
            reb_train_start: str | None = None
            reb_train_end: str | None = None
            reb_test_start: str | None = None
            reb_test_end: str | None = None
            if strategy_type == "walk_forward_optimization":
                # Lookback window ends strictly at d_curr index in prices
                curr_loc = prices.index.get_loc(d_curr)
                train_slice = prices.iloc[max(0, curr_loc - training_window) : curr_loc]
                reb_train_start = str(train_slice.index[0])
                reb_train_end = str(train_slice.index[-1])
                reb_test_start = str(d_curr)
                reb_test_end = str(sim_dates[min(n_sim_days - 1, step_i + test_window)])
                solve_res = _solve_walk_forward_weights(
                    train_prices=train_slice,
                    assets=assets,
                    objective=optimization_objective,
                    risk_free_rate=risk_free_rate,
                    periods_per_year=periods_per_year,
                )
                new_target_w = solve_res.weights
                reb_solver_status = solve_res.solver_status
                reb_solver_warnings = solve_res.solver_warnings
            elif strategy_type == "equal_weight":
                new_target_w = {a: 1.0 / n_assets for a in assets}
            else:
                new_target_w = dict(current_target_w)

            # Calculate turnover and itemized friction
            reb_turnover = calculate_turnover(drifted_weights, new_target_w)
            reb_legs = {
                a: abs(new_target_w.get(a, 0.0) - drifted_weights.get(a, 0.0)) * v_net_pre
                for a in assets
            }
            traded_notional = sum(reb_legs.values())
            cost_bd = calculate_detailed_transaction_costs(reb_legs, eff_cost_cfg)
            slip_bd = calculate_detailed_slippage_and_impact(reb_legs, _dollar_vols_at(d_curr), eff_slip_cfg)
            liq_warns = _liquidity_warnings_at(d_curr, reb_legs)
            trans_cost = cost_bd.total_transaction_cost
            slip_cost = slip_bd.total_slippage_cost
            friction = trans_cost + slip_cost

            # Only execute if turnover exceeds numerical noise
            if reb_turnover > 1e-5:
                cash_before_reb = cash_net
                v_net_post = v_net_pre - friction
                new_w_sum = sum(new_target_w.values())
                cash_net = max(0.0, v_net_post * (1.0 - new_w_sum))
                cash_gross = max(0.0, v_gross * (1.0 - new_w_sum))
                holdings_net = {a: v_net_post * new_target_w[a] for a in assets}
                holdings_gross = {a: v_gross * new_target_w[a] for a in assets}
                current_target_w = new_target_w

                total_turnover += reb_turnover
                total_trans_costs += trans_cost
                total_slip_costs += slip_cost
                total_comm_costs += cost_bd.commission_cost
                total_exch_costs += cost_bd.exchange_fee_cost
                total_tax_costs += cost_bd.tax_cost
                total_fixed_costs += cost_bd.fixed_fee_cost
                total_impact_costs += slip_bd.market_impact_cost
                num_rebalances += 1
                days_since_rebalance = 0

                rebalance_events.append(
                    RebalanceEvent(
                        date=d_curr,
                        reason=f"Scheduled {rebalance_frequency.capitalize()} Rebalance",
                        turnover=reb_turnover,
                        traded_notional=traded_notional,
                        transaction_cost=trans_cost,
                        slippage_cost=slip_cost,
                        portfolio_value_before=v_net_pre,
                        portfolio_value_after=v_net_post,
                        pre_weights=drifted_weights,
                        post_weights=dict(new_target_w),
                        solver_status=reb_solver_status,
                        solver_warnings=reb_solver_warnings,
                        cash_before=cash_before_reb,
                        cash_after=cash_net,
                        commission_cost=cost_bd.commission_cost,
                        exchange_fee_cost=cost_bd.exchange_fee_cost,
                        tax_cost=cost_bd.tax_cost,
                        fixed_fee_cost=cost_bd.fixed_fee_cost,
                        market_impact_cost=slip_bd.market_impact_cost,
                        training_start_date=reb_train_start,
                        training_end_date=reb_train_end,
                        test_start_date=reb_test_start,
                        test_end_date=reb_test_end,
                        liquidity_warnings=liq_warns,
                    )
                )

        v_net = v_net_post

        # Portfolio simple returns for day step_i
        ret_gross = (v_gross - v_gross_prev) / v_gross_prev if v_gross_prev > 0 else 0.0
        ret_net = (v_net - v_net_prev) / v_net_prev if v_net_prev > 0 else 0.0

        daily_rets_gross.append(ret_gross)
        daily_rets_net.append(ret_net)

        # Drawdowns
        if v_gross > peak_gross:
            peak_gross = v_gross
        dd_gross = (v_gross - peak_gross) / peak_gross if peak_gross > 0 else 0.0

        if v_net > peak_net:
            peak_net = v_net
        dd_net = (v_net - peak_net) / peak_net if peak_net > 0 else 0.0

        equity_curve.append(
            EquityPoint(
                date=d_curr,
                portfolio_value_net=v_net,
                portfolio_value_gross=v_gross,
                return_net=ret_net,
                return_gross=ret_gross,
                drawdown_net=dd_net,
                drawdown_gross=dd_gross,
            )
        )

    # 4. Compute performance and risk summary
    series_net = pd.Series(daily_rets_net, index=sim_dates[1:])
    series_gross = pd.Series(daily_rets_gross, index=sim_dates[1:])
    equity_net_vals = [pt.portfolio_value_net for pt in equity_curve]
    equity_gross_vals = [pt.portfolio_value_gross for pt in equity_curve]

    metrics = compute_backtest_metrics(
        daily_returns_net=series_net,
        daily_returns_gross=series_gross,
        equity_net=equity_net_vals,
        equity_gross=equity_gross_vals,
        initial_capital=initial_capital,
        dates=sim_dates,
        periods_per_year=periods_per_year,
        risk_free_rate=risk_free_rate,
        total_turnover=total_turnover,
        total_transaction_costs=total_trans_costs,
        total_slippage_costs=total_slip_costs,
        number_of_rebalances=num_rebalances,
        benchmark_returns=benchmark_returns,
        total_commission_costs=total_comm_costs,
        total_exchange_fee_costs=total_exch_costs,
        total_tax_costs=total_tax_costs,
        total_fixed_fee_costs=total_fixed_costs,
        total_market_impact_costs=total_impact_costs,
    )

    return metrics, equity_curve, rebalance_events
