"""
Pure mathematical functions for calculating portfolio turnover, traded notional,
transaction costs, and execution slippage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Any


@dataclass(frozen=True)
class TransactionCostConfig:
    """
    User-configurable transaction cost assumptions.
    Distinguishes proportional fees (commission, exchange, tax) from fixed per-trade fees
    and optional per-instrument proportional overrides.
    """
    commission_bps: float = 10.0
    exchange_fee_bps: float = 0.0
    tax_bps: float = 0.0
    fixed_fee_per_trade: float = 0.0
    per_asset_fee_bps: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class SlippageAndImpactConfig:
    """
    User-configurable execution slippage and market-impact approximation.
    Note: Historical bid/ask and order-book depth are unavailable in daily OHLCV datasets;
    spread and square-root volume impact are parametric approximations.
    """
    fixed_slippage_bps: float = 5.0
    spread_bps: float = 0.0
    impact_coeff_bps: float = 0.0
    max_participation_rate: float | None = None


@dataclass(frozen=True)
class TransactionCostBreakdown:
    commission_cost: float
    exchange_fee_cost: float
    tax_cost: float
    fixed_fee_cost: float
    total_transaction_cost: float


@dataclass(frozen=True)
class SlippageImpactBreakdown:
    fixed_slippage_cost: float
    spread_cost: float
    market_impact_cost: float
    total_slippage_cost: float


@dataclass(frozen=True)
class LiquidityAssessment:
    asset: str
    order_notional: float
    dollar_volume: float | None
    participation_rate: float | None
    max_fillable_notional: float | None
    unfilled_notional: float
    warning: str | None = None


def _round_currency(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def calculate_detailed_transaction_costs(
    traded_notionals_by_asset: dict[str, float],
    config: TransactionCostConfig,
) -> TransactionCostBreakdown:
    """
    Computes itemized transaction costs across traded asset legs without double-counting.
    Uses Decimal arithmetic for deterministic financial accounting.
    """
    comm = Decimal("0")
    exch = Decimal("0")
    tax = Decimal("0")
    fixed = Decimal("0")
    bps_div = Decimal("10000")

    for asset, raw_notional in traded_notionals_by_asset.items():
        notional = Decimal(str(max(0.0, float(raw_notional))))
        if notional <= Decimal("0"):
            continue
        asset_comm_bps = Decimal(str(config.per_asset_fee_bps.get(asset, config.commission_bps)))
        if asset_comm_bps > 0:
            comm += notional * (asset_comm_bps / bps_div)
        if config.exchange_fee_bps > 0:
            exch += notional * (Decimal(str(config.exchange_fee_bps)) / bps_div)
        if config.tax_bps > 0:
            tax += notional * (Decimal(str(config.tax_bps)) / bps_div)
        if config.fixed_fee_per_trade > 0:
            fixed += Decimal(str(config.fixed_fee_per_trade))

    total = comm + exch + tax + fixed
    return TransactionCostBreakdown(
        commission_cost=_round_currency(comm),
        exchange_fee_cost=_round_currency(exch),
        tax_cost=_round_currency(tax),
        fixed_fee_cost=_round_currency(fixed),
        total_transaction_cost=_round_currency(total),
    )


def calculate_detailed_slippage_and_impact(
    traded_notionals_by_asset: dict[str, float],
    dollar_volumes_by_asset: dict[str, float | None],
    config: SlippageAndImpactConfig,
) -> SlippageImpactBreakdown:
    """
    Computes fixed slippage, parametric half-spread cost, and optional square-root
    participation market impact where daily dollar volume is available.
    """
    fixed_slip = Decimal("0")
    spread_cost = Decimal("0")
    impact_cost = Decimal("0")
    bps_div = Decimal("10000")

    for asset, raw_notional in traded_notionals_by_asset.items():
        notional_f = max(0.0, float(raw_notional))
        if notional_f <= 0.0:
            continue
        notional = Decimal(str(notional_f))
        if config.fixed_slippage_bps > 0:
            fixed_slip += notional * (Decimal(str(config.fixed_slippage_bps)) / bps_div)
        if config.spread_bps > 0:
            # Half-spread per one-way traded notional
            spread_cost += notional * (Decimal(str(config.spread_bps)) * Decimal("0.5") / bps_div)
        if config.impact_coeff_bps > 0:
            dv = dollar_volumes_by_asset.get(asset)
            if dv is not None and math.isfinite(dv) and dv > 0.0:
                part = notional_f / dv
                impact_bps = float(config.impact_coeff_bps) * math.sqrt(part)
                impact_cost += notional * (Decimal(str(impact_bps)) / bps_div)

    total = fixed_slip + spread_cost + impact_cost
    return SlippageImpactBreakdown(
        fixed_slippage_cost=_round_currency(fixed_slip),
        spread_cost=_round_currency(spread_cost),
        market_impact_cost=_round_currency(impact_cost),
        total_slippage_cost=_round_currency(total),
    )


def assess_order_liquidity(
    asset: str,
    order_notional: float,
    close_price: float,
    volume: float | None,
    max_participation_rate: float | None = None,
) -> LiquidityAssessment:
    """
    Evaluates order notional against daily dollar volume and optional participation cap.
    Explicitly flags missing volume and participation breaches.
    """
    notional = max(0.0, float(order_notional))
    if notional <= 0.0:
        return LiquidityAssessment(
            asset=asset,
            order_notional=0.0,
            dollar_volume=None,
            participation_rate=0.0,
            max_fillable_notional=None,
            unfilled_notional=0.0,
        )

    if volume is None or not math.isfinite(volume) or volume <= 0.0 or close_price <= 0.0:
        return LiquidityAssessment(
            asset=asset,
            order_notional=notional,
            dollar_volume=None,
            participation_rate=None,
            max_fillable_notional=None,
            unfilled_notional=0.0,
            warning=(
                f"{asset}: daily volume unavailable or zero; liquidity capacity cannot be verified "
                f"for order notional {notional:,.2f}."
            )
            if max_participation_rate is not None
            else None,
        )

    dollar_vol = float(volume) * float(close_price)
    part_rate = notional / dollar_vol

    if max_participation_rate is not None and max_participation_rate > 0.0:
        max_fill = dollar_vol * float(max_participation_rate)
        unfilled = max(0.0, notional - max_fill)
        warn = None
        if unfilled > 0.0:
            warn = (
                f"{asset}: order notional {notional:,.2f} ({part_rate:.2%} of daily dollar volume) "
                f"exceeds max participation rate {max_participation_rate:.2%} "
                f"(capacity {max_fill:,.2f}, excess {unfilled:,.2f})."
            )
        return LiquidityAssessment(
            asset=asset,
            order_notional=notional,
            dollar_volume=dollar_vol,
            participation_rate=part_rate,
            max_fillable_notional=max_fill,
            unfilled_notional=unfilled,
            warning=warn,
        )

    return LiquidityAssessment(
        asset=asset,
        order_notional=notional,
        dollar_volume=dollar_vol,
        participation_rate=part_rate,
        max_fillable_notional=None,
        unfilled_notional=0.0,
    )


def calculate_turnover(
    pre_weights: dict[str, float],
    target_weights: dict[str, float],
) -> float:
    """
    Computes two-sided portfolio turnover:
        tau = 0.5 * sum_i |w_{target, i} - w_{pre, i}|

    Parameters:
        pre_weights: Normalized dictionary of current portfolio weights before rebalance.
        target_weights: Normalized dictionary of target portfolio weights.

    Returns:
        Turnover fraction bounded between 0.0 (no trade) and 1.0 (complete liquidation/reallocation).
    """
    all_assets = set(pre_weights.keys()).union(set(target_weights.keys()))
    abs_diff_sum = sum(
        abs(target_weights.get(a, 0.0) - pre_weights.get(a, 0.0))
        for a in all_assets
    )
    return float(0.5 * abs_diff_sum)


def calculate_traded_notional(
    pre_weights: dict[str, float],
    target_weights: dict[str, float],
    portfolio_value: float,
) -> float:
    """
    Calculates total two-sided traded gross notional across all buy and sell orders:
        Traded Notional = V * sum_i |w_{target, i} - w_{pre, i}| = 2.0 * tau * V

    Parameters:
        pre_weights: Current portfolio weights before rebalancing.
        target_weights: Desired portfolio weights after rebalancing.
        portfolio_value: Total pre-rebalance portfolio equity.

    Returns:
        Absolute currency amount traded across all buying and selling legs.
    """
    if portfolio_value <= 0.0:
        return 0.0

    all_assets = set(pre_weights.keys()).union(set(target_weights.keys()))
    diff_sum = sum(
        abs(target_weights.get(a, 0.0) - pre_weights.get(a, 0.0))
        for a in all_assets
    )
    return float(diff_sum * portfolio_value)


def calculate_transaction_cost(
    traded_notional: float,
    fee_bps: float,
) -> float:
    """
    Computes broker/exchange transaction fee based on basis-point rate:
        Cost = Traded Notional * (fee_bps / 10,000)

    Parameters:
        traded_notional: Total currency value of all buy and sell transactions.
        fee_bps: Proportional fee rate in basis points (10.0 bps = 0.0010 = 0.1%).

    Returns:
        Currency fee amount deducted from portfolio cash/equity.
    """
    if traded_notional <= 0.0 or fee_bps <= 0.0:
        return 0.0
    return float(traded_notional * (fee_bps / 10_000.0))


def calculate_slippage_cost(
    traded_notional: float,
    slippage_bps: float,
) -> float:
    """
    Computes execution price slippage drag based on basis-point rate:
        Slippage = Traded Notional * (slippage_bps / 10,000)

    Parameters:
        traded_notional: Total currency value of all buy and sell transactions.
        slippage_bps: Slippage rate in basis points (5.0 bps = 0.0005 = 0.05%).

    Returns:
        Currency slippage cost deducted from portfolio equity.
    """
    if traded_notional <= 0.0 or slippage_bps <= 0.0:
        return 0.0
    return float(traded_notional * (slippage_bps / 10_000.0))
