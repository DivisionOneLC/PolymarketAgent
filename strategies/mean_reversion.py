"""
Mean reversion strategy for prediction markets.

Detects when market prices deviate significantly from recent averages
and fades the extreme move, betting on reversion to the mean.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass
from typing import Any

from core.models import Market
from strategies.base import StrategySignal

logger = logging.getLogger(__name__)


@dataclass
class _PriceTrack:
    """Rolling price history for a single market."""

    prices: deque[float]
    last_signal_price: float | None = None

    @property
    def count(self) -> int:
        return len(self.prices)

    def mean(self) -> float:
        if not self.prices:
            return 0.0
        return sum(self.prices) / len(self.prices)

    def std(self) -> float:
        if len(self.prices) < 2:
            return 0.0
        mu = self.mean()
        variance = sum((p - mu) ** 2 for p in self.prices) / (len(self.prices) - 1)
        return math.sqrt(variance)

    def z_score(self, price: float) -> float:
        """Number of standard deviations from the rolling mean."""
        s = self.std()
        if s == 0:
            return 0.0
        return (price - self.mean()) / s


class MeanReversionStrategy:
    """
    Fades extreme moves in prediction-market prices.

    When the YES price moves more than ``entry_threshold_std`` standard
    deviations from its rolling mean, the strategy generates a signal
    to bet on reversion.  Signals are suppressed once the price returns
    to within ``exit_threshold_std`` of the mean.

    Implements the Strategy protocol.
    """

    name: str = "mean_reversion"

    def __init__(
        self,
        lookback_periods: int = 20,
        entry_threshold_std: float = 2.0,
        exit_threshold_std: float = 0.5,
        max_position_pct: float = 0.08,
        min_data_points: int = 5,
    ) -> None:
        self.lookback_periods = lookback_periods
        self.entry_threshold_std = entry_threshold_std
        self.exit_threshold_std = exit_threshold_std
        self.max_position_pct = max_position_pct
        self.min_data_points = min_data_points

        # condition_id -> rolling price tracker
        self._tracks: dict[str, _PriceTrack] = {}

    # ------------------------------------------------------------------
    # Strategy protocol
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        logger.info(
            "MeanReversionStrategy initialized "
            "(lookback=%d, entry_std=%.1f, exit_std=%.1f)",
            self.lookback_periods,
            self.entry_threshold_std,
            self.exit_threshold_std,
        )

    async def evaluate(self, **kwargs: Any) -> list[StrategySignal]:
        """
        Evaluate a batch of markets for mean-reversion opportunities.

        Keyword args
        ------------
        markets : list[Market]
            Markets to evaluate.
        """
        markets: list[Market] = kwargs.get("markets", [])
        signals: list[StrategySignal] = []

        for market in markets:
            if market.closed or not market.active:
                continue

            signal = self._evaluate_market(market)
            if signal is not None:
                signals.append(signal)

        return signals

    async def shutdown(self) -> None:
        self._tracks.clear()
        logger.info("MeanReversionStrategy shut down")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _get_track(self, condition_id: str) -> _PriceTrack:
        if condition_id not in self._tracks:
            self._tracks[condition_id] = _PriceTrack(
                prices=deque(maxlen=self.lookback_periods),
            )
        return self._tracks[condition_id]

    def _evaluate_market(self, market: Market) -> StrategySignal | None:
        price = market.yes_price
        if price <= 0.0 or price >= 1.0:
            return None

        track = self._get_track(market.condition_id)
        track.prices.append(price)

        if track.count < self.min_data_points:
            return None

        z = track.z_score(price)
        abs_z = abs(z)

        # Not enough deviation to enter
        if abs_z < self.entry_threshold_std:
            # If we had a prior signal and price reverted, clear it
            if track.last_signal_price is not None and abs_z < self.exit_threshold_std:
                track.last_signal_price = None
            return None

        # Suppress duplicate signals at roughly the same deviation
        if track.last_signal_price is not None:
            prev_z = track.z_score(track.last_signal_price)
            # Same direction and similar magnitude -> skip
            if (z * prev_z > 0) and abs(abs_z - abs(prev_z)) < 0.5:
                return None

        track.last_signal_price = price

        # Price far above mean -> overpriced YES -> bet NO (fade the move)
        # Price far below mean -> underpriced YES -> bet YES
        if z > 0:
            side = "NO"
            token_id = market.no_token_id
        else:
            side = "YES"
            token_id = market.yes_token_id

        # Confidence scales with how extreme the deviation is
        # 2.0 std -> ~0.50 confidence, 3.0 std -> ~0.75, 4.0+ std -> 1.0
        confidence = min((abs_z - self.entry_threshold_std + 1.0) / 2.0, 1.0)
        confidence = max(confidence, 0.0)

        # Size proportional to confidence, capped
        size_pct = min(confidence * self.max_position_pct, self.max_position_pct)

        mu = track.mean()
        std = track.std()

        return StrategySignal(
            strategy_name=self.name,
            market_condition_id=market.condition_id,
            token_id=token_id,
            side=side,
            confidence=round(confidence, 4),
            suggested_size_pct=round(size_pct, 4),
            reasoning=(
                f"YES price {price:.4f} is {z:+.2f} std devs from "
                f"rolling mean {mu:.4f} (std={std:.4f}, "
                f"lookback={track.count}). "
                f"Fading extreme move -> {side}."
            ),
            metadata={
                "z_score": round(z, 4),
                "rolling_mean": round(mu, 4),
                "rolling_std": round(std, 4),
                "current_price": price,
                "lookback_count": track.count,
                "entry_threshold": self.entry_threshold_std,
            },
        )
