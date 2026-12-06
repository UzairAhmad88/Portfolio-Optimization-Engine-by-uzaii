"""
Provider-neutral market data adapter interfaces, standardized error hierarchy,
retry-with-backoff reliability policy, provider registry, and deterministic mock adapter.

Workstream 31.2 & Phase 4 (Market-Data Infrastructure):
- Decouples the quant engine from specific external vendor schemas.
- Explicit provider capability matrix (raw prices, adjusted close, splits, dividends, announcement timestamps, revisions).
- Never silently substitutes another provider when a requested provider fails.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import random
import time
from typing import Any, Callable, Literal, TypeVar

from app.market_data.corporate_actions import CorporateActionEvent, CorporateActionType

T = TypeVar("T")

PriceAdjustmentPolicy = Literal["raw", "split_adjusted", "total_return"]


# =============================================================================
# Standardized Provider Error Hierarchy (Workstream D)
# =============================================================================


class ProviderError(Exception):
    """Base exception for market-data provider failures."""

    def __init__(self, message: str, *, provider_id: str = "unknown", is_transient: bool = False) -> None:
        super().__init__(message)
        self.provider_id = provider_id
        self.is_transient = is_transient


class ProviderConnectionError(ProviderError):
    def __init__(self, message: str, *, provider_id: str = "unknown") -> None:
        super().__init__(message, provider_id=provider_id, is_transient=True)


class ProviderTimeoutError(ProviderError):
    def __init__(self, message: str, *, provider_id: str = "unknown") -> None:
        super().__init__(message, provider_id=provider_id, is_transient=True)


class ProviderRateLimitError(ProviderError):
    def __init__(self, message: str, *, provider_id: str = "unknown", retry_after_seconds: float | None = None) -> None:
        super().__init__(message, provider_id=provider_id, is_transient=True)
        self.retry_after_seconds = retry_after_seconds


class ProviderAuthError(ProviderError):
    """Permanent authentication/credential error (never retried)."""

    def __init__(self, message: str, *, provider_id: str = "unknown") -> None:
        super().__init__(message, provider_id=provider_id, is_transient=False)


class ProviderInvalidResponseError(ProviderError):
    """Permanent malformed/schema-invalid response error (never retried)."""

    def __init__(self, message: str, *, provider_id: str = "unknown") -> None:
        super().__init__(message, provider_id=provider_id, is_transient=False)


class ProviderUnsupportedError(ProviderError):
    """Permanent unsupported operation/market/interval error (never retried)."""

    def __init__(self, message: str, *, provider_id: str = "unknown") -> None:
        super().__init__(message, provider_id=provider_id, is_transient=False)


def execute_with_retry(
    operation: Callable[[], T],
    *,
    max_retries: int = 3,
    base_delay_seconds: float = 0.02,
    max_delay_seconds: float = 0.5,
    jitter: bool = True,
    jitter_fn: Callable[[], float] = random.random,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """
    Executes a provider call with bounded exponential backoff and optional jitter.
    Only retries transient ProviderError instances (timeouts, rate limits, connection errors).
    Permanent failures (Auth, InvalidResponse, Unsupported) fail immediately.
    """
    attempt = 0
    while True:
        try:
            return operation()
        except ProviderError as exc:
            if not exc.is_transient or attempt >= max_retries:
                raise
            delay = min(max_delay_seconds, base_delay_seconds * (2 ** attempt))
            if isinstance(exc, ProviderRateLimitError) and exc.retry_after_seconds is not None:
                delay = min(max_delay_seconds, max(delay, exc.retry_after_seconds))
            if jitter:
                delay = delay * (0.5 + float(jitter_fn()) * 0.5)
            sleep_fn(delay)
            attempt += 1


# =============================================================================
# Standardized Request, Normalized Bar, Metadata & Health Contracts
# =============================================================================


@dataclass(frozen=True)
class ProviderCapabilities:
    """
    Explicit declared capabilities and coverage limits of a market data provider.
    """
    provider_name: str
    supports_raw_ohlcv: bool = True
    supports_provider_adj_close: bool = False
    supports_splits: bool = False
    supports_dividends: bool = False
    supports_symbol_changes: bool = False
    supports_announcement_timestamps: bool = False  # Crucial for strict Point-in-Time safety
    supports_source_revisions: bool = False
    coverage_markets: list[str] = field(default_factory=lambda: ["US", "PSX"])
    licensing_mode: str = "proprietary_research"
    is_live: bool = False
    configured: bool = True
    notes: str = ""


@dataclass(frozen=True)
class MarketDataRequest:
    symbol: str
    market: str
    start_date: date
    end_date: date
    interval: str = "1d"
    price_adjustment_policy: PriceAdjustmentPolicy = "raw"

    def normalized_symbol(self) -> str:
        return self.symbol.strip().upper()

    def normalized_market(self) -> str:
        return self.market.strip().upper()


@dataclass(frozen=True)
class NormalizedPriceBar:
    date: date
    ticker: str
    market: str
    currency: str
    close: float
    open: float | None = None
    high: float | None = None
    low: float | None = None
    adj_close: float | None = None
    volume: float | None = None
    timezone: str = "UTC"


@dataclass(frozen=True)
class InstrumentMetadata:
    symbol: str
    market: str
    currency: str
    exchange: str
    name: str | None = None
    is_active: bool = True


@dataclass(frozen=True)
class ProviderHealthStatus:
    provider_id: str
    healthy: bool
    is_live: bool
    configured: bool
    message: str
    checked_at: str


@dataclass(frozen=True)
class ProviderFetchResult:
    provider_id: str
    provider_version: str
    retrieved_at: str
    requested_start: str
    requested_end: str
    actual_start: str | None
    actual_end: str | None
    interval: str
    price_adjustment_policy: PriceAdjustmentPolicy
    timezone: str
    bars: list[NormalizedPriceBar]
    warnings: list[str] = field(default_factory=list)


# =============================================================================
# Provider Adapter Base & Implementations
# =============================================================================


class MarketDataProviderAdapter(ABC):
    """
    Provider-neutral interface for market data ingestion.
    """

    provider_version: str = "1.0"

    def __init__(self, provider_id: str, capabilities: ProviderCapabilities) -> None:
        self.provider_id = provider_id
        self.capabilities = capabilities

    @abstractmethod
    def fetch_price_bars(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        """
        Fetches price observations for the given asset and date range.
        Must return list of dicts with at minimum:
        {'date': date, 'ticker': str, 'market': str, 'close': float, 'currency': str, ...}
        """
        pass

    @abstractmethod
    def fetch_corporate_actions(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[CorporateActionEvent]:
        """
        Fetches corporate action events for the given asset and date range.
        """
        pass

    def fetch_normalized(self, request: MarketDataRequest) -> ProviderFetchResult:
        """
        Standardized normalized fetch wrapper with interval/adjustment/date validation.
        """
        if request.start_date > request.end_date:
            raise ProviderInvalidResponseError(
                f"start_date ({request.start_date}) cannot be after end_date ({request.end_date}).",
                provider_id=self.provider_id,
            )
        if request.interval != "1d":
            raise ProviderUnsupportedError(
                f"Interval '{request.interval}' is unsupported by '{self.provider_id}' (only '1d' supported).",
                provider_id=self.provider_id,
            )
        if (
            request.price_adjustment_policy != "raw"
            and not self.capabilities.supports_provider_adj_close
        ):
            raise ProviderUnsupportedError(
                f"Adjustment policy '{request.price_adjustment_policy}' is unsupported by '{self.provider_id}'.",
                provider_id=self.provider_id,
            )

        raw_bars = self.fetch_price_bars(
            ticker=request.normalized_symbol(),
            market=request.normalized_market(),
            start_date=request.start_date,
            end_date=request.end_date,
        )
        norm_bars: list[NormalizedPriceBar] = []
        for b in raw_bars:
            try:
                d_val = b["date"] if isinstance(b["date"], date) else date.fromisoformat(str(b["date"]))
                close_val = float(b["close"])
                norm_bars.append(
                    NormalizedPriceBar(
                        date=d_val,
                        ticker=str(b["ticker"]).strip().upper(),
                        market=str(b["market"]).strip().upper(),
                        currency=str(b["currency"]).strip().upper(),
                        close=close_val,
                        open=float(b["open"]) if b.get("open") is not None else None,
                        high=float(b["high"]) if b.get("high") is not None else None,
                        low=float(b["low"]) if b.get("low") is not None else None,
                        adj_close=float(b["adj_close"]) if b.get("adj_close") is not None else None,
                        volume=float(b["volume"]) if b.get("volume") is not None else None,
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderInvalidResponseError(
                    f"Malformed bar record from '{self.provider_id}': {exc}",
                    provider_id=self.provider_id,
                ) from exc

        norm_bars.sort(key=lambda x: x.date)
        actual_start = norm_bars[0].date.isoformat() if norm_bars else None
        actual_end = norm_bars[-1].date.isoformat() if norm_bars else None
        return ProviderFetchResult(
            provider_id=self.provider_id,
            provider_version=self.provider_version,
            retrieved_at=datetime.now(UTC).isoformat(),
            requested_start=request.start_date.isoformat(),
            requested_end=request.end_date.isoformat(),
            actual_start=actual_start,
            actual_end=actual_end,
            interval=request.interval,
            price_adjustment_policy=request.price_adjustment_policy,
            timezone="UTC",
            bars=norm_bars,
            warnings=[] if norm_bars else [f"Provider '{self.provider_id}' returned 0 bars for {request.normalized_symbol()}."],
        )

    def get_instrument_metadata(self, ticker: str, market: str) -> InstrumentMetadata:
        norm_m = market.strip().upper()
        return InstrumentMetadata(
            symbol=ticker.strip().upper(),
            market=norm_m,
            currency="PKR" if norm_m == "PSX" else "USD",
            exchange=norm_m,
        )

    def health_check(self) -> ProviderHealthStatus:
        return ProviderHealthStatus(
            provider_id=self.provider_id,
            healthy=True,
            is_live=self.capabilities.is_live,
            configured=self.capabilities.configured,
            message="Operational",
            checked_at=datetime.now(UTC).isoformat(),
        )


class CSVUploadAdapter(MarketDataProviderAdapter):
    """
    Adapter representing market data ingested via user-provided CSV upload.
    Explicitly documents that CSV files provide raw bars and optional provider adjusted closes,
    but cannot guarantee strict point-in-time announcement timestamps unless explicitly provided.
    """

    def __init__(self) -> None:
        caps = ProviderCapabilities(
            provider_name="csv_upload",
            supports_raw_ohlcv=True,
            supports_provider_adj_close=True,
            supports_splits=True,
            supports_dividends=True,
            supports_symbol_changes=False,
            supports_announcement_timestamps=False,
            supports_source_revisions=False,
            coverage_markets=["US", "PSX"],
            licensing_mode="user_supplied",
            is_live=False,
            configured=True,
            notes="User-provided CSV uploads. Strict PIT verification requires explicit announcement_date metadata.",
        )
        super().__init__(provider_id="csv_upload", capabilities=caps)

    def fetch_price_bars(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        # CSV ingestion is handled via service.register_csv_dataset
        return []

    def fetch_corporate_actions(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[CorporateActionEvent]:
        return []


class DeterministicMockProviderAdapter(MarketDataProviderAdapter):
    """
    Deterministic synthetic market-data provider for automated testing (zero network calls).
    Supports configurable failure modes ('timeout', 'rate_limit', 'auth', 'malformed', 'empty').
    """

    def __init__(
        self,
        *,
        failure_mode: str | None = None,
        fail_first_n: int = 0,
    ) -> None:
        caps = ProviderCapabilities(
            provider_name="mock_deterministic",
            supports_raw_ohlcv=True,
            supports_provider_adj_close=True,
            supports_splits=True,
            supports_dividends=True,
            supports_symbol_changes=False,
            supports_announcement_timestamps=True,
            supports_source_revisions=False,
            coverage_markets=["US", "PSX"],
            licensing_mode="synthetic_test_only",
            is_live=False,
            configured=True,
            notes="Deterministic synthetic mock provider for automated testing only.",
        )
        super().__init__(provider_id="mock_deterministic", capabilities=caps)
        self.failure_mode = failure_mode
        self.fail_first_n = fail_first_n
        self.call_count = 0

    def _maybe_inject_failure(self) -> None:
        self.call_count += 1
        if self.failure_mode is None:
            return
        if self.fail_first_n > 0 and self.call_count > self.fail_first_n:
            return
        if self.failure_mode == "timeout":
            raise ProviderTimeoutError("Simulated upstream timeout.", provider_id=self.provider_id)
        if self.failure_mode == "rate_limit":
            raise ProviderRateLimitError("Simulated 429 rate limit.", provider_id=self.provider_id, retry_after_seconds=0.01)
        if self.failure_mode == "connection":
            raise ProviderConnectionError("Simulated network connection reset.", provider_id=self.provider_id)
        if self.failure_mode == "auth":
            raise ProviderAuthError("Simulated 401 invalid API credential.", provider_id=self.provider_id)

    def fetch_price_bars(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        self._maybe_inject_failure()
        if self.failure_mode == "empty":
            return []
        if self.failure_mode == "malformed":
            return [{"date": "not-a-date", "ticker": ticker, "market": market, "close": "NaN"}]

        norm_t = ticker.strip().upper()
        norm_m = market.strip().upper()
        currency = "PKR" if norm_m == "PSX" else "USD"

        bars: list[dict[str, Any]] = []
        cur = start_date
        price = 100.0
        step = 0
        while cur <= end_date:
            if cur.weekday() < 5:  # Mon-Fri
                delta = ((step % 5) - 2) * 0.4
                close_p = round(max(1.0, price + delta), 4)
                bars.append(
                    {
                        "date": cur,
                        "ticker": norm_t,
                        "market": norm_m,
                        "currency": currency,
                        "open": round(close_p - 0.5, 4),
                        "high": round(close_p + 1.0, 4),
                        "low": round(close_p - 1.0, 4),
                        "close": close_p,
                        "adj_close": close_p,
                        "volume": 100_000.0 + step * 500.0,
                    }
                )
                price = close_p
                step += 1
            cur += timedelta(days=1)
        return bars

    def fetch_corporate_actions(
        self,
        ticker: str,
        market: str,
        start_date: date,
        end_date: date,
    ) -> list[CorporateActionEvent]:
        self._maybe_inject_failure()
        return []


class ProviderRegistry:
    """
    Registry of market-data provider adapters.
    Never silently substitutes a fallback provider when a requested provider fails.
    """

    def __init__(self) -> None:
        self._providers: dict[str, MarketDataProviderAdapter] = {}
        self.register(CSVUploadAdapter())

    def register(self, adapter: MarketDataProviderAdapter) -> None:
        self._providers[adapter.provider_id] = adapter

    def get(self, provider_id: str) -> MarketDataProviderAdapter:
        if provider_id not in self._providers:
            raise ProviderUnsupportedError(
                f"Market-data provider '{provider_id}' is not registered or configured.",
                provider_id=provider_id,
            )
        return self._providers[provider_id]

    def list_capabilities(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for pid, adapter in self._providers.items():
            caps = adapter.capabilities
            results.append(
                {
                    "provider_id": pid,
                    "provider_name": caps.provider_name,
                    "is_live": caps.is_live,
                    "configured": caps.configured,
                    "licensing_mode": caps.licensing_mode,
                    "coverage_markets": caps.coverage_markets,
                    "supports_raw_ohlcv": caps.supports_raw_ohlcv,
                    "supports_provider_adj_close": caps.supports_provider_adj_close,
                    "supports_splits": caps.supports_splits,
                    "supports_dividends": caps.supports_dividends,
                    "supports_announcement_timestamps": caps.supports_announcement_timestamps,
                    "notes": caps.notes,
                }
            )
        return results


provider_registry = ProviderRegistry()
