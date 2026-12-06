"""
Deterministic, provider-aware & adjustment-policy-aware market-data cache.

Workstream C (Phase 4):
- Deterministic SHA-256 cache keys isolating (provider_id, symbol, market, dates, interval, price_adjustment_policy).
- Thread-safe LRU eviction + TTL freshness policy.
- Explicit cache hit/miss/stale diagnostics.
- Explicit invalidation by provider or (symbol, market).
- Zero external Redis dependency.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
import hashlib
import json
import threading
import time
from typing import Any


@dataclass(frozen=True)
class CacheLookupResult:
    hit: bool
    stale: bool
    key: str
    value: Any
    age_seconds: float | None = None


class MarketDataCache:
    """
    Thread-safe bounded LRU+TTL cache with strict provider & adjustment-policy isolation.
    """

    def __init__(self, max_entries: int = 256, ttl_seconds: float = 300.0) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1.")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._lock = threading.RLock()
        self._store: OrderedDict[str, tuple[float, dict[str, str], Any]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._invalidations = 0

    @staticmethod
    def build_key(
        *,
        provider_id: str,
        symbol: str,
        market: str,
        start_date: date | str,
        end_date: date | str,
        interval: str = "1d",
        price_adjustment_policy: str = "raw",
        dataset_id: str | None = None,
    ) -> str:
        payload: dict[str, str] = {
            "provider_id": provider_id.strip().lower(),
            "symbol": symbol.strip().upper(),
            "market": market.strip().upper(),
            "start_date": start_date.isoformat() if isinstance(start_date, date) else str(start_date),
            "end_date": end_date.isoformat() if isinstance(end_date, date) else str(end_date),
            "interval": interval.strip().lower(),
            "price_adjustment_policy": price_adjustment_policy.strip().lower(),
        }
        if dataset_id is not None:
            payload["dataset_id"] = str(dataset_id).strip()
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get(
        self,
        *,
        provider_id: str,
        symbol: str,
        market: str,
        start_date: date | str,
        end_date: date | str,
        interval: str = "1d",
        price_adjustment_policy: str = "raw",
        dataset_id: str | None = None,
        allow_stale: bool = False,
        now_fn: Any = time.monotonic,
    ) -> CacheLookupResult:
        key = self.build_key(
            provider_id=provider_id,
            symbol=symbol,
            market=market,
            start_date=start_date,
            end_date=end_date,
            interval=interval,
            price_adjustment_policy=price_adjustment_policy,
            dataset_id=dataset_id,
        )
        now = float(now_fn())
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return CacheLookupResult(hit=False, stale=False, key=key, value=None)

            created_at, _, val = entry
            age = now - created_at
            is_expired = age >= self.ttl_seconds
            if is_expired and not allow_stale:
                self._store.pop(key, None)
                self._misses += 1
                return CacheLookupResult(hit=False, stale=True, key=key, value=None, age_seconds=age)

            self._store.move_to_end(key)
            self._hits += 1
            return CacheLookupResult(hit=True, stale=is_expired, key=key, value=val, age_seconds=age)

    def set(
        self,
        *,
        provider_id: str,
        symbol: str,
        market: str,
        start_date: date | str,
        end_date: date | str,
        value: Any,
        interval: str = "1d",
        price_adjustment_policy: str = "raw",
        dataset_id: str | None = None,
        now_fn: Any = time.monotonic,
    ) -> str:
        key = self.build_key(
            provider_id=provider_id,
            symbol=symbol,
            market=market,
            start_date=start_date,
            end_date=end_date,
            interval=interval,
            price_adjustment_policy=price_adjustment_policy,
            dataset_id=dataset_id,
        )
        meta = {
            "provider_id": provider_id.strip().lower(),
            "symbol": symbol.strip().upper(),
            "market": market.strip().upper(),
        }
        now = float(now_fn())
        with self._lock:
            if key in self._store:
                self._store.pop(key)
            while len(self._store) >= self.max_entries:
                self._store.popitem(last=False)
                self._evictions += 1
            self._store[key] = (now, meta, value)
        return key

    def invalidate_provider(self, provider_id: str) -> int:
        target = provider_id.strip().lower()
        with self._lock:
            keys = [k for k, (_, m, _) in self._store.items() if m["provider_id"] == target]
            for k in keys:
                self._store.pop(k, None)
            self._invalidations += len(keys)
            return len(keys)

    def invalidate_symbol(self, symbol: str, market: str | None = None) -> int:
        sym = symbol.strip().upper()
        mkt = market.strip().upper() if market else None
        with self._lock:
            keys = [
                k
                for k, (_, m, _) in self._store.items()
                if m["symbol"] == sym and (mkt is None or m["market"] == mkt)
            ]
            for k in keys:
                self._store.pop(k, None)
            self._invalidations += len(keys)
            return len(keys)

    def clear(self) -> None:
        with self._lock:
            self._invalidations += len(self._store)
            self._store.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "size": len(self._store),
                "max_entries": self.max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "invalidations": self._invalidations,
            }


market_data_cache = MarketDataCache()
