"""
Market data fetching from Polymarket Gamma API and CLOB API.

Uses httpx async clients with connection pooling, retry logic,
and rate limiting.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from core.config import PolymarketConfig
from core.models import Market

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Rate limiter: max 10 requests/second shared across all clients
# ---------------------------------------------------------------------------

_rate_semaphore = asyncio.Semaphore(10)

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAYS = [1.0, 2.0, 4.0]  # Exponential backoff


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict | None = None,
    timeout: float = 15.0,
) -> httpx.Response:
    """Make an HTTP request with rate limiting and exponential backoff retry."""
    last_exc: Exception | None = None

    for attempt in range(MAX_RETRIES):
        async with _rate_semaphore:
            try:
                resp = await client.request(
                    method, url, params=params, timeout=timeout
                )
                resp.raise_for_status()
                return resp
            except (httpx.HTTPStatusError, httpx.RequestError, httpx.TimeoutException) as exc:
                last_exc = exc
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAYS[attempt]
                    logger.warning(
                        "Request to %s failed (attempt %d/%d): %s. Retrying in %.1fs",
                        url,
                        attempt + 1,
                        MAX_RETRIES,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    logger.error(
                        "Request to %s failed after %d attempts: %s",
                        url,
                        MAX_RETRIES,
                        exc,
                    )

    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Gamma API (public, no auth required)
# ---------------------------------------------------------------------------


class GammaClient:
    """Fetches enriched market metadata from the Gamma API using async httpx."""

    def __init__(self, config: PolymarketConfig):
        self.base_url = config.gamma_api_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Accept": "application/json"},
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
            ),
        )

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def _get(self, path: str, params: dict | None = None) -> Any:
        resp = await _request_with_retry(
            self._client, "GET", path, params=params
        )
        return resp.json()

    async def get_markets(
        self,
        limit: int = 50,
        active: bool = True,
        closed: bool = False,
        order: str = "volume24hr",
        ascending: bool = False,
    ) -> list[Market]:
        """Fetch a page of markets sorted by volume."""
        params: dict[str, Any] = {
            "limit": limit,
            "active": str(active).lower(),
            "closed": str(closed).lower(),
            "order": order,
            "ascending": str(ascending).lower(),
        }
        raw_markets = await self._get("/markets", params=params)
        return [self._parse_market(m) for m in raw_markets if self._is_valid(m)]

    async def get_market(self, condition_id: str) -> Market | None:
        """Fetch a single market by condition ID."""
        try:
            data = await self._get(f"/markets/{condition_id}")
            if self._is_valid(data):
                return self._parse_market(data)
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            logger.warning("Failed to fetch market %s: %s", condition_id, e)
        return None

    async def search_markets(self, query: str, limit: int = 20) -> list[Market]:
        """Text search across markets (client-side filter)."""
        all_markets = await self.get_markets(limit=200)
        query_lower = query.lower()
        return [
            m
            for m in all_markets
            if query_lower in m.question.lower()
            or query_lower in m.description.lower()
        ][:limit]

    async def get_events(self, limit: int = 20) -> list[dict]:
        """Fetch events (groups of related markets)."""
        return await self._get("/events", params={"limit": limit})

    # ------ parsing ------

    @staticmethod
    def _is_valid(data: dict) -> bool:
        """Check if raw market data has required fields."""
        return bool(
            data.get("condition_id")
            and data.get("question")
            and data.get("tokens")
        )

    @staticmethod
    def _parse_market(data: dict) -> Market:
        """Convert raw Gamma API response to our Market model."""
        tokens = data.get("tokens", [])
        outcome_prices: list[float] = []
        token_ids: list[str] = []
        outcomes: list[str] = []

        for tok in tokens:
            outcomes.append(tok.get("outcome", ""))
            token_ids.append(tok.get("token_id", ""))
            try:
                outcome_prices.append(float(tok.get("price", 0)))
            except (ValueError, TypeError):
                outcome_prices.append(0.0)

        return Market(
            condition_id=data["condition_id"],
            question=data.get("question", ""),
            description=data.get("description", ""),
            outcomes=outcomes,
            outcome_prices=outcome_prices,
            token_ids=token_ids,
            volume=float(data.get("volume", 0) or 0),
            liquidity=float(data.get("liquidity", 0) or 0),
            end_date=data.get("end_date_iso", data.get("end_date", "")),
            category=data.get("category", ""),
            active=data.get("active", True),
            closed=data.get("closed", False),
            raw=data,
        )


# ---------------------------------------------------------------------------
# CLOB API price helpers (public, no auth)
# ---------------------------------------------------------------------------


class CLOBPriceClient:
    """Light async wrapper around public CLOB endpoints for live prices."""

    def __init__(self, config: PolymarketConfig):
        self.base_url = config.clob_api_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
            ),
        )

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def get_price(self, token_id: str, side: str = "buy") -> float | None:
        """Get the current best price for a token."""
        try:
            resp = await _request_with_retry(
                self._client,
                "GET",
                "/price",
                params={"token_id": token_id, "side": side},
            )
            data = resp.json()
            return float(data.get("price", 0))
        except Exception as e:
            logger.warning("Price fetch failed for %s: %s", token_id, e)
            return None

    async def get_orderbook(self, token_id: str) -> dict | None:
        """Get the full orderbook for a token."""
        try:
            resp = await _request_with_retry(
                self._client,
                "GET",
                "/book",
                params={"token_id": token_id},
            )
            return resp.json()
        except Exception as e:
            logger.warning("Orderbook fetch failed for %s: %s", token_id, e)
            return None
