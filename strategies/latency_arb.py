"""
Latency arbitrage strategy for crypto-price markets.

Polymarket runs 15-minute BTC/ETH/SOL resolution markets that
update slower than centralized exchanges. This strategy detects
momentum on Binance and buys the mispriced side before Polymarket
catches up.

Async rewrite — uses httpx for non-blocking Binance API calls and
implements the Strategy protocol for orchestrator integration.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from strategies.base import StrategySignal

logger = logging.getLogger(__name__)


@dataclass
class PriceSignal:
    """A detected price momentum signal."""

    symbol: str
    exchange_price: float
    price_change_pct: float
    direction: str  # "UP" or "DOWN"
    timestamp: float
    confidence: float  # 0-1


class BinancePriceFeed:
    """Async price feed from the Binance public API."""

    BASE_URL = "https://api.binance.com/api/v3"

    SYMBOLS: dict[str, str] = {
        "BTC": "BTCUSDT",
        "ETH": "ETHUSDT",
        "SOL": "SOLUSDT",
    }

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._price_history: dict[str, list[tuple[float, float]]] = {
            sym: [] for sym in self.SYMBOLS
        }

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=5.0)
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def get_price(self, symbol: str) -> float | None:
        """Get current price for a symbol (BTC, ETH, SOL)."""
        pair = self.SYMBOLS.get(symbol.upper())
        if not pair:
            return None

        try:
            client = await self._ensure_client()
            resp = await client.get(
                f"{self.BASE_URL}/ticker/price",
                params={"symbol": pair},
            )
            resp.raise_for_status()
            price = float(resp.json()["price"])

            history = self._price_history[symbol.upper()]
            history.append((time.time(), price))
            # Keep last 100 data points
            if len(history) > 100:
                self._price_history[symbol.upper()] = history[-100:]

            return price
        except Exception as e:
            logger.warning("Binance price fetch failed for %s: %s", symbol, e)
            return None

    def get_momentum(self, symbol: str, window_seconds: int = 60) -> float:
        """
        Calculate price momentum over a time window.

        Returns fractional change (e.g. 0.005 = +0.5%).
        """
        history = self._price_history.get(symbol.upper(), [])
        if len(history) < 2:
            return 0.0

        now = time.time()
        cutoff = now - window_seconds
        window_prices = [(t, p) for t, p in history if t >= cutoff]
        if len(window_prices) < 2:
            return 0.0

        oldest_price = window_prices[0][1]
        latest_price = window_prices[-1][1]

        if oldest_price == 0:
            return 0.0

        return (latest_price - oldest_price) / oldest_price


@dataclass
class _SymbolMarketMapping:
    """Maps a crypto symbol to its Polymarket condition/token."""

    symbol: str
    condition_id: str
    yes_token_id: str
    no_token_id: str
    current_yes_price: float = 0.0


class LatencyArbStrategy:
    """
    Detects mispricing between Binance spot prices and Polymarket
    crypto resolution markets.

    Strategy:
    1. Async-poll Binance for real-time prices
    2. Detect significant momentum (> threshold in short window)
    3. Map momentum direction to YES/NO side on the corresponding
       Polymarket resolution market
    4. Weight signal strength by momentum magnitude

    Implements the Strategy protocol.
    """

    name: str = "latency_arb"

    def __init__(
        self,
        momentum_threshold: float = 0.004,  # 0.4%
        window_seconds: int = 60,
        max_signal_strength: float = 3.0,
        max_position_pct: float = 0.10,
    ) -> None:
        self.feed = BinancePriceFeed()
        self.momentum_threshold = momentum_threshold
        self.window_seconds = window_seconds
        self.max_signal_strength = max_signal_strength
        self.max_position_pct = max_position_pct
        # symbol -> market mapping, set via configure()
        self._mappings: dict[str, _SymbolMarketMapping] = {}

    # ------------------------------------------------------------------
    # Strategy protocol
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Warm up the HTTP client."""
        await self.feed._ensure_client()
        logger.info(
            "LatencyArbStrategy initialized (threshold=%.2f%%)",
            self.momentum_threshold * 100,
        )

    async def evaluate(self, **kwargs: Any) -> list[StrategySignal]:
        """
        Evaluate current conditions and return trade signals.

        Keyword args
        ------------
        symbols : list[str] | None
            Crypto symbols to scan.  Defaults to all tracked symbols.
        mappings : dict[str, _SymbolMarketMapping] | None
            Override or supply symbol-to-market mappings at call time.
        """
        symbols: list[str] | None = kwargs.get("symbols")
        if kwargs.get("mappings"):
            self._mappings.update(kwargs["mappings"])

        signals = await self._check_signals(symbols)
        return self._signals_to_strategy(signals)

    async def shutdown(self) -> None:
        """Close the HTTP client."""
        await self.feed.close()
        logger.info("LatencyArbStrategy shut down")

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def configure_market(
        self,
        symbol: str,
        condition_id: str,
        yes_token_id: str,
        no_token_id: str,
        current_yes_price: float = 0.0,
    ) -> None:
        """Register a Polymarket resolution market for a crypto symbol."""
        self._mappings[symbol.upper()] = _SymbolMarketMapping(
            symbol=symbol.upper(),
            condition_id=condition_id,
            yes_token_id=yes_token_id,
            no_token_id=no_token_id,
            current_yes_price=current_yes_price,
        )

    async def check_signals(self, symbols: list[str] | None = None) -> list[PriceSignal]:
        """Public async convenience — returns raw PriceSignals."""
        return await self._check_signals(symbols)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _check_signals(self, symbols: list[str] | None = None) -> list[PriceSignal]:
        if symbols is None:
            symbols = list(BinancePriceFeed.SYMBOLS.keys())

        signals: list[PriceSignal] = []
        for sym in symbols:
            price = await self.feed.get_price(sym)
            if price is None:
                continue

            momentum = self.feed.get_momentum(sym, self.window_seconds)
            if abs(momentum) < self.momentum_threshold:
                continue

            direction = "UP" if momentum > 0 else "DOWN"
            # Confidence scales linearly from threshold to max_signal_strength * threshold
            raw_strength = abs(momentum) / self.momentum_threshold
            confidence = min(raw_strength / self.max_signal_strength, 1.0)

            signal = PriceSignal(
                symbol=sym,
                exchange_price=price,
                price_change_pct=round(momentum * 100, 4),
                direction=direction,
                timestamp=time.time(),
                confidence=round(confidence, 3),
            )
            signals.append(signal)
            logger.info(
                "Momentum signal: %s %s %.4f%% (confidence: %.2f)",
                sym, direction, momentum * 100, confidence,
            )

        return signals

    def _signals_to_strategy(self, raw_signals: list[PriceSignal]) -> list[StrategySignal]:
        """Convert raw PriceSignals into StrategySignals using market mappings."""
        results: list[StrategySignal] = []

        for sig in raw_signals:
            mapping = self._mappings.get(sig.symbol)
            if mapping is None:
                logger.debug(
                    "No market mapping for %s — skipping strategy signal", sig.symbol,
                )
                continue

            # Momentum UP means the asset is rising -> resolution more likely
            # to land above current market price -> buy YES
            if sig.direction == "UP":
                side = "YES"
                token_id = mapping.yes_token_id
            else:
                side = "NO"
                token_id = mapping.no_token_id

            # Size proportional to confidence, capped
            size_pct = min(sig.confidence * self.max_position_pct, self.max_position_pct)

            results.append(
                StrategySignal(
                    strategy_name=self.name,
                    market_condition_id=mapping.condition_id,
                    token_id=token_id,
                    side=side,
                    confidence=sig.confidence,
                    suggested_size_pct=round(size_pct, 4),
                    reasoning=(
                        f"{sig.symbol} {sig.direction} {sig.price_change_pct}% "
                        f"in {self.window_seconds}s window on Binance "
                        f"(price ${sig.exchange_price:,.2f})"
                    ),
                    metadata={
                        "symbol": sig.symbol,
                        "exchange_price": sig.exchange_price,
                        "price_change_pct": sig.price_change_pct,
                        "direction": sig.direction,
                        "raw_confidence": sig.confidence,
                        "momentum_threshold": self.momentum_threshold,
                    },
                )
            )

        return results
